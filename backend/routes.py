import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from auth import admin_emails, optional_user_id
from db import db
from job_queue import HEARTBEAT, QUEUE_PAUSED, enqueue
from models import Book, Story, Channel, utcnow
from services import catalog
from services.ocr import MEDIA_ROOT
from services.limits import MAX_SECONDS, story_limits

async def story_mutation_guard(request: Request):
    from services.story_lock import mutation_lock, StoryBusy
    parts = request.url.path.strip("/").split("/")
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and len(parts) >= 3 and parts[:2] == ["api", "stories"] and parts[-1] != "stop":
        try:
            with mutation_lock(parts[2]):
                yield
        except StoryBusy as exc:
            raise HTTPException(409, str(exc))
    else:
        yield


router = APIRouter(prefix="/api", dependencies=[Depends(story_mutation_guard)])


def fix(doc):
    if doc and isinstance(doc.get("_id"), object) and not isinstance(doc.get("_id"), str):
        doc["_id"] = str(doc["_id"])
    return doc


# ---------- ownership helpers ----------
async def _current_user(request: Request) -> dict:
    """Return the authenticated user (or {}) — used to enforce content ownership."""
    uid = getattr(request.state, "user_id", None) or await optional_user_id(request)
    if not uid:
        return {}
    user = await db.users.find_one({"user_id": uid}, {"_id": 0}) or {}
    if not user:
        return {"user_id": uid}
    user["is_admin"] = (user.get("role") == "admin"
                       or user.get("email", "").lower() in admin_emails())
    return user


async def _owner_filter(request: Request) -> dict:
    """Return a Mongo filter enforcing per-account content isolation (admins bypass)."""
    user = await _current_user(request)
    if user.get("is_admin"):
        return {}
    uid = user.get("user_id") or ""
    # Empty owner_id string means "legacy pre-scoping data" — only the owner and admins
    # will see anything.  Anonymous requests see nothing.
    return {"owner_id": uid}


async def _owned_story(request: Request, story_id: str) -> dict:
    """Fetch a story only if the caller is its owner (or an admin).  404 otherwise."""
    filt = {"_id": story_id, **(await _owner_filter(request))}
    story = await db.stories.find_one(filt)
    if not story:
        raise HTTPException(404, "story not found")
    return story


def _refuse_final(s: dict):
    """Owner 2026-11-28: an approved / published story is finished — no re-script, re-render, repair or scene edit."""
    if s.get("status") in ("approved", "published"):
        raise HTTPException(409, "this story is approved for upload — it is final and is not worked on again")


async def _owned_book(request: Request, book_id: str) -> dict:
    filt = {"_id": book_id, **(await _owner_filter(request))}
    book = await db.books.find_one(filt)
    if not book:
        raise HTTPException(404, "book not found")
    return book


# ---------- wallet charging ----------
async def _active_render(story_id: str) -> bool:
    return bool(await db.jobs.count_documents(
        {"type": "produce", "ref_id": story_id, "status": {"$in": ["queued", "running"]}}))


async def _reserve(story: dict):
    """Reserve the per-video token cost from the story owner (402 if short).
    Ownerless legacy stories are not charged."""
    import credits
    owner = story.get("owner_id") or ""
    return await credits.reserve_for_video(owner, story) if owner else None


async def _enqueue_produce(story_id: str, label: str, res) -> Optional[str]:
    import credits
    job_id = await enqueue("produce", story_id, label,
                           payload={"reservation_id": res["id"]} if res else None)
    if not job_id and res:
        await credits.release_reservation(res["id"], "duplicate render request")
    return job_id


async def _release_queued(job: dict, reason: str = "stopped before render started"):
    """A queued job that is cancelled never reaches a worker, so refund here.
    Running jobs are refunded by the worker when it raises JobCancelled."""
    import credits
    if job.get("status") == "queued":
        await credits.release_reservation((job.get("payload") or {}).get("reservation_id"), reason)


# ---------- health ----------
@router.get("/")
async def root():
    return {"message": "StoryForge API is running", "time": utcnow().isoformat()}


# ---------- channels ----------
@router.get("/channels")
async def list_channels():
    out = []
    async for c in db.channels.find().sort("created_at", 1):
        out.append(Channel.from_mongo(c).model_dump())
    return out


@router.put("/channels/{channel_id}")
async def update_channel(channel_id: str, body: dict):
    allowed = {"name", "description", "language", "tone", "voice", "voice_speed",
               "voice_volume", "music_mood",
               "music_volume", "safety_level", "style_prefix", "cta_text", "is_kids",
               "expressive_voice"}
    patch = {k: v for k, v in body.items() if k in allowed}
    res = await db.channels.update_one({"_id": channel_id}, {"$set": patch})
    if res.matched_count == 0:
        raise HTTPException(404, "channel not found")
    c = await db.channels.find_one({"_id": channel_id})
    return Channel.from_mongo(c).model_dump()


# ---------- books ----------
@router.post("/books/upload")
async def upload_book(request: Request, file: UploadFile = File(...), channel_id: str = Form(...)):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are accepted")
    data = await file.read()
    if len(data) > 120 * 1024 * 1024:
        raise HTTPException(400, "PDF too large (max 120MB)")
    book = Book(filename=file.filename, channel_id=channel_id, size_bytes=len(data),
                owner_id=await optional_user_id(request))
    from services import storage
    result = storage.put_object(
        f"{storage.APP_NAME}/uploads/{book.id}/{file.filename}",
        data, "application/pdf")
    book.storage_path = result["path"]
    await db.books.insert_one(book.to_mongo())
    await enqueue("ocr", book.id, f"OCR: {file.filename}")
    return book.model_dump()


@router.get("/books")
async def list_books(request: Request):
    out = []
    async for b in db.books.find(await _owner_filter(request)).sort("created_at", -1):
        story_count = await db.stories.count_documents({"book_id": b["_id"]})
        d = Book.from_mongo(b).model_dump()
        d["pages"] = []  # the Upload page polls this every 3 s and never shows page text; a 977-page book is MBs
        d["story_count"] = story_count
        out.append(d)
    return out


@router.get("/books/{book_id}")
async def get_book(book_id: str, request: Request):
    b = await _owned_book(request, book_id)
    stories = []
    async for s in db.stories.find({"book_id": book_id}).sort("created_at", 1):
        stories.append(Story.from_mongo(s).model_dump())
    d = Book.from_mongo(b).model_dump()
    d["pages"] = d["pages"][:3]  # preview only
    d["stories"] = stories
    return d


# ---------- stories ----------
@router.post("/books/{book_id}/reocr")
async def reocr_book(book_id: str, request: Request):
    b = await _owned_book(request, book_id)
    if b["status"] in ("ocr_running", "segmenting"):
        raise HTTPException(409, "OCR already in progress")
    await db.books.update_one({"_id": book_id}, {"$set": {
        "status": "uploaded", "progress": 0, "pages": [], "structured": {},
        "error": "", "total_pages": 0}})
    job_id = await enqueue("ocr", book_id, f"Re-OCR: {b.get('filename', '')}")
    return {"job_id": job_id}


@router.get("/stories")
async def list_stories(request: Request, channel_id: Optional[str] = None, status: Optional[str] = None):
    q = dict(await _owner_filter(request))
    if channel_id and channel_id != "all":
        q["channel_id"] = channel_id
    if status and status != "all":
        q["status"] = status
    out = []
    async for s in db.stories.find(q).sort("created_at", -1):
        out.append(Story.from_mongo(s).model_dump())
    return out


def _versioned_frames(d: dict) -> dict:
    """Scene stills get a ?v=<mtime> URL: the path never changes when a director edit or a redraw replaces the picture,
    so browsers kept showing the cached old image (2026-10-27). The final video already gets ?v= when rebuilt."""
    m = d.get("media") or {}
    fr = m.get("frames")
    if isinstance(fr, list):
        out = []
        for u in fr:
            if isinstance(u, str) and u.startswith("/api/media/") and "?" not in u:
                try:
                    u = f"{u}?v={int((MEDIA_ROOT / u[len('/api/media/'):]).stat().st_mtime)}"
                except OSError:
                    pass
            out.append(u)
        m["frames"] = out
    return d


@router.get("/stories/{story_id}")
async def get_story(story_id: str, request: Request):
    s = await _owned_story(request, story_id)
    return _versioned_frames(Story.from_mongo(s).model_dump())


@router.post("/stories/{story_id}/script")
async def gen_script(story_id: str, request: Request):
    s = await _owned_story(request, story_id)
    _refuse_final(s)
    if s["status"] in ("scripting",):
        raise HTTPException(409, "script already being generated")
    await db.stories.update_one({"_id": story_id}, {"$set": {"status": "scripting", "error": ""}})
    job_id = await enqueue("script", story_id, f"Script: {s.get('title_english') or s.get('title_hindi', story_id)}")
    return {"job_id": job_id}


@router.post("/stories/{story_id}/produce")
async def produce(story_id: str, request: Request):
    s = await _owned_story(request, story_id)
    _refuse_final(s)
    if not s.get("script", {}).get("chunks"):
        raise HTTPException(409, "generate the script first")
    if await _active_render(story_id):
        return {"job_id": None}
    clips = await _clip_readiness(s)
    if s.get("mode") == "stock":
        from services import stock
        if not any(stock.configured().values()):
            raise HTTPException(503, "Stock footage is not set up on this server (PEXELS_API_KEY / PIXABAY_API_KEY)")
    res = await _reserve(s)
    stage = (f"Queued · {clips['clips']} scene clip(s), ~{clips['eta_minutes']} min — runs in the background"
             if clips["clips"] else "Queued")
    await db.stories.update_one({"_id": story_id}, {"$set": {"status": "rendering", "stage": stage, "error": ""}})
    job_id = await _enqueue_produce(story_id, f"Produce: {s.get('title_english') or s.get('title_hindi', story_id)}", res)
    return {"job_id": job_id, "tokens_reserved": (res or {}).get("amount", 0),
            "price_lines": (res or {}).get("lines", []), **clips}


@router.post("/stories/{story_id}/stop")
async def stop_story(story_id: str, request: Request):
    """Cancel the running/queued produce (or improve) job for this story."""
    await _owned_story(request, story_id)
    j = await db.jobs.find_one(
        {"ref_id": story_id, "type": {"$in": ["produce", "improve", "segment_fix", "edit_request"]},
         "status": {"$in": ["queued", "running"]}},
        sort=[("created_at", -1)])
    if not j:
        raise HTTPException(409, "no active render job for this story")
    from job_queue import cancel_job
    await db.jobs.update_one({"_id": j["_id"]}, {"$set": {
        "status": "cancelled", "error": "stopped by user", "finished_at": utcnow()}})
    cancel_job(j["_id"])
    await _release_queued(j)
    await db.stories.update_one(
        {"_id": story_id, "status": "rendering"},
        {"$set": {"status": "script_ready", "stage": "Stopped by user", "error": ""}})
    return {"ok": True, "job_id": j["_id"]}


@router.post("/jobs/{job_id}/cancel")
async def cancel_job_endpoint(job_id: str, request: Request):
    from job_queue import cancel_job
    j = await db.jobs.find_one({"_id": job_id})
    if not j:
        raise HTTPException(404, "job not found")
    ref_id = j.get("ref_id") or ""
    if ref_id and ref_id != "system":
        # Only the owner (or admin) may cancel a job attached to a story.
        await _owned_story(request, ref_id)
    else:
        user = await _current_user(request)
        if not user.get("is_admin"):
            raise HTTPException(404, "job not found")
    await db.jobs.update_one({"_id": job_id, "status": {"$in": ["queued", "running"]}},
                             {"$set": {"status": "cancelled", "error": "stopped by user",
                                       "finished_at": utcnow()}})
    cancel_job(job_id)
    await _release_queued(j)
    if ref_id and ref_id != "system":
        await db.stories.update_one(
            {"_id": ref_id, "status": "rendering"},
            {"$set": {"status": "script_ready", "stage": "Stopped by user", "error": ""}})
    return {"ok": True}


class PauseBody(BaseModel):
    paused: bool


@router.post("/queue/pause")
async def queue_pause(body: PauseBody):
    from job_queue import QUEUE_PAUSED
    QUEUE_PAUSED["paused"] = bool(body.paused)
    await db.settings.update_one({"key": "queue"},
                                 {"$set": {"paused": bool(body.paused)}}, upsert=True)
    return {"paused": QUEUE_PAUSED["paused"]}


@router.get("/settings/scheduler")
async def get_scheduler():
    doc = await db.settings.find_one({"key": "scheduler"}) or {}
    return {"engagement_hours": float(doc.get("engagement_hours", 6.0)),
            "news_hours": float(doc.get("news_hours", 6.0)),
            "queue_paused": QUEUE_PAUSED["paused"]}


class SchedulerBody(BaseModel):
    engagement_hours: Optional[float] = None
    news_hours: Optional[float] = None


@router.put("/settings/scheduler")
async def put_scheduler(body: SchedulerBody):
    patch = {}
    if body.engagement_hours is not None:
        patch["engagement_hours"] = max(0.25, min(72.0, float(body.engagement_hours)))
    if body.news_hours is not None:
        patch["news_hours"] = max(0.5, min(72.0, float(body.news_hours)))
    if patch:
        await db.settings.update_one({"key": "scheduler"},
                                     {"$set": {**patch, "updated_at": utcnow()}}, upsert=True)
    return await get_scheduler()


class SegmentRegenerateBody(BaseModel):
    kind: str = "all"  # script | voice | visual | all | motion (re-take the clip) | edit (image edit, see `edit`)
    notes: str = ""    # review comments (Studio image worker) / motion direction for kind=motion
    edit: dict = {}    # kind=edit: {"op": edit|background|relight|inpaint, "prompt": str, "box": [x1,y1,x2,y2] 0-1000}


@router.post("/stories/{story_id}/segments/{index}/regenerate")
async def regen_segment(story_id: str, index: int, request: Request, body: Optional[SegmentRegenerateBody] = None):
    s = await _owned_story(request, story_id)
    _refuse_final(s)
    if await _render_active(story_id):
        raise HTTPException(409, "this video is rendering — use the director after the render finishes")
    chunks = (s.get("script") or {}).get("chunks") or []
    if index < 0 or index >= len(chunks):
        raise HTTPException(400, "invalid segment index")
    kind = (body.kind if body else "all").strip().lower()
    from pipeline import EDIT_OPS, REGEN_KINDS
    if kind not in REGEN_KINDS:
        raise HTTPException(400, f"kind must be {'|'.join(sorted(REGEN_KINDS))}")
    edit = {}
    if kind == "edit":
        e = body.edit or {}
        edit = {"op": str(e.get("op") or "edit"), "prompt": str(e.get("prompt") or "").strip()[:800], "box": e.get("box"),
                "asset_id": str(e.get("asset_id") or "")[:200]}
        if edit["asset_id"] and not await db.assets.find_one({"_id": edit["asset_id"]}, {"_id": 1}):
            raise HTTPException(400, "that library asset does not exist")
        if edit["op"] == "undo":  # back to the still from before the last image edit
            if not (MEDIA_ROOT / "frames" / story_id / f"{index:02d}.prev.png").is_file():
                raise HTTPException(400, "this scene has no earlier image to go back to")
        elif edit["op"] not in EDIT_OPS or not (edit["prompt"] or edit["asset_id"]) or (edit["op"] == "background_ref" and not edit["asset_id"]):
            raise HTTPException(400, f"image edit needs op ({'|'.join(EDIT_OPS)}) and a prompt")
        if edit["op"] == "inpaint" and not (isinstance(edit["box"], list) and len(edit["box"]) == 4
                                             and all(isinstance(v, (int, float)) and 0 <= v <= 1000 for v in edit["box"])):
            raise HTTPException(400, "inpaint needs box [x1, y1, x2, y2] in 0-1000")
    if kind in {"motion", "edit"} and s.get("mode") == "stock":
        raise HTTPException(400, "stock-footage scenes have no generated still to edit or animate")
    job_id = await enqueue("segment_fix", story_id, f"{'Image edit' if kind == 'edit' else 'Regenerate ' + kind} · segment {index + 1}",
                           payload={"index": index, "kind": kind, "notes": (body.notes if body else "").strip()[:2000], "edit": edit})
    if not job_id:
        raise HTTPException(409, "this story already has a scene job queued — wait for it to finish")
    return {"job_id": job_id}


@router.post("/stories/{story_id}/recover")
async def recover_story(story_id: str, request: Request):
    from services.recovery import plan
    s = await _owned_story(request, story_id)
    if s.get("status") not in ("needs_rework", "failed", "edits_requested"):
        raise HTTPException(409, "Recovery is available for videos needing correction")
    if await db.jobs.count_documents({"ref_id": story_id, "status": {"$in": ["queued", "running"]}}):
        raise HTTPException(409, "A job for this video is already queued or running")
    decision = plan(s)
    if not decision["action"]:
        raise HTTPException(409, decision["reason"])
    jid = await enqueue(decision["action"], story_id, "Recovery: " + decision["reason"])
    if not jid:
        raise HTTPException(409, "Recovery already queued")
    await db.stories.update_one({"_id": story_id}, {"$set": {"stage": decision["reason"] + " — queued", "media.recovery": decision}})
    return {"job_id": jid, **decision}


@router.post("/stories/{story_id}/shorts")
async def make_short(story_id: str, request: Request):
    """A 60-90 s 9:16 teaser of this video, frames redrawn natively in 9:16 (services/shorts)."""
    from services import shorts
    s = await _owned_story(request, story_id)
    if not (s.get("media") or {}).get("final"):
        raise HTTPException(400, "render the video first")
    if s.get("teaser_of"):
        raise HTTPException(400, "this is already a Short")
    try:
        out = await shorts.create(story_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    tid = out["short_id"]
    lock = await db.settings.find_one({"key": "production_lock"}) or {}
    if lock.get("locked"):  # an owner-started Short passes the calibration lock
        await db.settings.update_one({"key": "production_lock"}, {"$addToSet": {"allow": tid}})
    await db.stories.update_one({"_id": tid}, {"$set": {"status": "rendering", "stage": "Queued (9:16 Short)"}})
    out["job_id"] = await enqueue("produce", tid, f"9:16 Short: {s.get('title_english') or story_id}")
    return out


class IncludeBody(BaseModel):
    included: bool


@router.patch("/stories/{story_id}/segments/{index}/include")
async def include_segment(story_id: str, index: int, body: IncludeBody, request: Request):
    """Tick / untick a segment for the next re-compile (no media is touched)."""
    s = await _owned_story(request, story_id)
    chunks = (s.get("script") or {}).get("chunks") or []
    if await _render_active(story_id):
        raise HTTPException(409, "Wait for the active job to finish")
    if index < 0 or index >= len(chunks):
        raise HTTPException(400, "invalid segment index")
    await db.stories.update_one({"_id": story_id}, {"$set": {f"script.chunks.{index}.excluded": not body.included, "media.final_stale": True, "status": "edits_requested"}})
    n_ex = sum(1 for i, c in enumerate(chunks) if (c.get("excluded") if i != index else not body.included))
    return {"index": index, "included": body.included, "excluded_count": n_ex}


@router.post("/stories/{story_id}/recompile")
async def recompile_story(story_id: str, request: Request):
    """Rebuild the final video from the existing segment clips, without the excluded segments."""
    s = await _owned_story(request, story_id)
    _refuse_final(s)
    if not (MEDIA_ROOT / "clips" / story_id).exists():
        raise HTTPException(400, "this story has no rendered segments yet")
    if await db.jobs.count_documents({"ref_id": story_id, "status": {"$in": ["queued", "running"]}}):
        raise HTTPException(409, "a job for this story is already running — try again when it has finished")
    job_id = await enqueue("recompile", story_id, f"Re-compile: {s.get('title_english') or story_id}")
    return {"job_id": job_id}


class SceneEditBody(BaseModel):
    voiceover: Optional[str] = None
    visual: Optional[str] = None
    video_prompt: Optional[str] = None
    shot: Optional[str] = None
    camera: Optional[str] = None
    sfx: Optional[list[str]] = None
    cast: Optional[list[str]] = None
    lipsync: Optional[bool] = None     # talking character: the clip's mouth follows the narration (clip mode)


RENDER_TYPES = ["recover", "segment_fix", "script", "script_segment", "produce", "auto_repair", "restage", "improve", "edit_request", "recompile"]


async def _render_active(story_id: str) -> bool:
    """A render of THIS story is queued or running — a director change now would delete media the render is using
    (2026-10-27: an edit deleted 7 Yayati scenes mid-render and the final was assembled without them)."""
    return bool(await db.jobs.count_documents({"ref_id": story_id, "type": {"$in": RENDER_TYPES},
                                               "status": {"$in": ["queued", "running"]}}, limit=1))


@router.patch("/stories/{story_id}/scenes/{index}")
async def edit_scene(story_id: str, index: int, body: SceneEditBody, request: Request):
    """Director: change one scene's fields. Media that depend on a changed field are dropped so only that scene
    re-renders (voiceover → narration + clip; picture fields → still + clip; camera → clip; sfx → final mix only)."""
    from pipeline import _invalidate_caches
    from services import sfx, shots
    s = await _owned_story(request, story_id)
    _refuse_final(s)
    if s.get("status") in ("rendering", "scripting") or await _render_active(story_id):
        raise HTTPException(409, "wait for the active job to finish")
    chunks = (s.get("script") or {}).get("chunks") or []
    if not 0 <= index < len(chunks):
        raise HTTPException(400, "invalid scene index")
    ch, patch = chunks[index], body.model_dump(exclude_none=True)
    if "shot" in patch and patch["shot"] not in shots.SHOTS and patch["shot"] != "":
        raise HTTPException(400, f"shot must be one of {', '.join(shots.SHOTS)}")
    if "camera" in patch and patch["camera"] not in shots.CAMERAS:
        raise HTTPException(400, f"camera must be one of {', '.join(shots.CAMERAS)}")
    if "sfx" in patch:
        patch["sfx"] = [t for t in patch["sfx"] if t in sfx.TAGS][:2]
    if "cast" in patch:
        ids = {c.get("id") for c in s.get("characters") or []}
        if any(c not in ids for c in patch["cast"]) or len(patch["cast"]) > 4:
            raise HTTPException(400, "cast must be 0-4 ids of this story's characters")
    for k in ("voiceover", "visual", "video_prompt"):
        if k in patch:
            patch[k] = patch[k].strip()[:2500]
    if patch.get("voiceover") == "":
        raise HTTPException(400, "voiceover cannot be empty")
    if patch.get("lipsync") and s.get("mode") != "clip":
        raise HTTPException(400, "lip-sync needs AI video clips mode (it animates the speaking character's mouth)")
    changed = {k for k, v in patch.items() if ch.get(k) != v}
    if not changed:
        return {"changed": []}
    ch.update(patch)
    media_dir = MEDIA_ROOT
    if changed & {"voiceover"}:
        (media_dir / "audio" / story_id / f"{index:02d}.mp3").unlink(missing_ok=True)
    if changed & {"visual", "video_prompt", "shot", "cast"}:
        _invalidate_caches(story_id, {index})
    elif changed & {"voiceover", "camera", "lipsync"}:
        (media_dir / "clips" / story_id / f"{index:02d}.mp4").unlink(missing_ok=True)
    await db.stories.update_one({"_id": story_id}, {"$set": {
        f"script.chunks.{index}": ch, "updated_at": utcnow(), "media.final_stale": True,
        **({"status": "edits_requested", "stage": f"Scene {index + 1} edited — re-render to apply"}
           if s.get("status") in ("in_review", "approved", "needs_rework") else {})},
        "$push": {"edit_requests": {"notes": f"director edit scene {index + 1}: {', '.join(sorted(changed))}",
                                    "segments": [index], "at": utcnow()}}})
    return {"changed": sorted(changed)}


@router.post("/stories/{story_id}/scenes/{index}/motion-reference")
async def upload_motion_reference(story_id: str, index: int, request: Request, file: UploadFile = File(...)):
    """Motion transfer (roadmap #10): a short video of the movement (a person dancing, fighting, gesturing…); the
    scene's character performs it (Wan2.2-Animate on the studio GPU). Clip mode, local studio engine."""
    import hashlib
    from pipeline import clip_engine
    from services import media, studio_video
    s = await _owned_story(request, story_id)
    if s.get("status") in ("rendering", "scripting"):
        raise HTTPException(409, "wait for the active job to finish")
    if s.get("mode") != "clip" or clip_engine(s) != "studio":
        raise HTTPException(400, "motion transfer needs AI video clips mode with the Local Studio engine")
    if not studio_video.motion_available():
        raise HTTPException(503, "motion transfer is not installed on this server")
    chunks = (s.get("script") or {}).get("chunks") or []
    if not 0 <= index < len(chunks):
        raise HTTPException(400, "invalid scene index")
    data = await file.read()
    if len(data) > 60 * 1024 * 1024:
        raise HTTPException(413, "motion reference must be under 60 MB")
    d = MEDIA_ROOT / "motion_refs" / story_id
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f"upload-{index:02d}{Path(file.filename or 'x.mp4').suffix.lower()[:6]}"
    tmp.write_bytes(data)
    dur = media.ffprobe_duration(tmp)
    if not dur or dur < 1.0:
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, "that file is not a playable video (min 1 s)")
    name = f"{index:02d}-{hashlib.sha256(data).hexdigest()[:10]}.mp4"
    await media.run_ffmpeg("ffmpeg", "-y", "-i", str(tmp), "-an", "-t", "10", "-vf", "scale=-2:960", "-c:v", "libx264",
                           "-crf", "18", "-pix_fmt", "yuv420p", str(d / name))
    tmp.unlink(missing_ok=True)
    chunks[index]["motion_ref"] = name
    (MEDIA_ROOT / "clips" / story_id / f"{index:02d}.mp4").unlink(missing_ok=True)
    await db.stories.update_one({"_id": story_id}, {"$set": {f"script.chunks.{index}": chunks[index], "updated_at": utcnow()}})
    return {"motion_ref": name, "seconds": round(min(dur, 10.0), 1)}


@router.delete("/stories/{story_id}/scenes/{index}/motion-reference")
async def delete_motion_reference(story_id: str, index: int, request: Request):
    s = await _owned_story(request, story_id)
    chunks = (s.get("script") or {}).get("chunks") or []
    if not 0 <= index < len(chunks) or not chunks[index].get("motion_ref"):
        raise HTTPException(404, "no motion reference on this scene")
    (MEDIA_ROOT / "motion_refs" / story_id / chunks[index].pop("motion_ref")).unlink(missing_ok=True)
    (MEDIA_ROOT / "clips" / story_id / f"{index:02d}.mp4").unlink(missing_ok=True)
    await db.stories.update_one({"_id": story_id}, {"$set": {f"script.chunks.{index}": chunks[index], "updated_at": utcnow()}})
    return {"ok": True}


@router.post("/stories/{story_id}/scenes/{index}/split")
async def split_scene(story_id: str, index: int, request: Request):
    """Director: Smart Shot one scene — 2 framed shots (wide, then close/low angle) cut on a sentence boundary."""
    from services import multishot
    s = await _owned_story(request, story_id)
    _refuse_final(s)
    if s.get("status") in ("rendering", "scripting"):
        raise HTTPException(409, "wait for the active job to finish")
    chunks = (s.get("script") or {}).get("chunks") or []
    if not 0 <= index < len(chunks):
        raise HTTPException(400, "invalid scene index")
    new, mapping = multishot.expand(chunks, s.get("characters") or [], only={index})
    if len(new) == len(chunks):
        raise HTTPException(400, "this scene's narration is too short to cut into shots (needs two sentences of 5+ words)")
    max_scenes, _ = story_limits(s)
    if len(new) > max_scenes:
        raise HTTPException(400, f"a story can have at most {max_scenes} scenes")
    multishot.renumber_media(story_id, mapping)
    remap = lambda xs: sorted({n for i in xs if i in mapping for n in mapping[i]})
    upd = {"script.chunks": new, "updated_at": utcnow(), "media.frame_qc": {}, "media.clip_report": {}}
    if s.get("clip_scenes"):
        upd["clip_scenes"] = remap(s["clip_scenes"])
    if s.get("status") in ("in_review", "approved", "needs_rework"):
        upd.update(status="edits_requested", stage=f"Scene {index + 1} split into {len(mapping[index])} shots — re-render to apply")
    await db.stories.update_one({"_id": story_id}, {"$set": upd})
    return {"shots": mapping[index], "scenes": len(new)}


@router.post("/stories/{story_id}/improve")
async def improve_story(story_id: str, request: Request):
    s = await _owned_story(request, story_id)
    _refuse_final(s)
    if not s.get("script", {}).get("chunks"):
        raise HTTPException(409, "generate the script first")
    if len(s.get("improvements") or []) >= 2:
        raise HTTPException(409, "improvement budget exhausted (2 rounds max)")
    if s["status"] == "rendering":
        raise HTTPException(409, "pipeline busy")
    await db.stories.update_one({"_id": story_id}, {"$set": {
        "status": "rendering", "stage": "Improvement coach queued", "error": ""}})
    job_id = await enqueue("improve", story_id,
                           f"Improve: {s.get('title_english') or s.get('title_hindi', story_id)[:40]}")
    return {"job_id": job_id}


# ---------- prompt / script based creation ----------
class CreateBody(BaseModel):
    title: str = ""
    source_text: str
    video_type: str = "mythology_moral"
    channel_key: str = ""      # if set, use this channel directly (bypasses video_type)
    length_seconds: int = 90
    mode: str = "slide"  # slide | clip | storyboard | stock
    render: dict = {}            # render settings (services/render_opts); the owner's saved preset fills the rest
    clip_coverage: str = "mix"   # clip mode: mix | full
    clip_engine: str = "studio"  # clip mode: studio | gemini_veo | cloud
    clip_cloud_model: str = ""   # cloud engine: services/cloud_video.MODELS key
    create_mode: str = "auto"  # auto (parse-verbatim / AI-write) | segment (LLM segment existing script)
    library_characters: list[str] = []  # character library ids to cast (AI-written stories start with them)
    template: str = ""                  # services/templates id (recorded on the story)


def _template_id(body) -> str:
    from services import templates
    return body.template if getattr(body, "template", "") in templates.BY_ID else ""


def _clip_fields(body, mode: str) -> dict:
    if mode != "clip":
        return {}
    from services import cloud_video
    return {"clip_coverage": body.clip_coverage if body.clip_coverage in catalog.CLIP_COVERAGES else "mix",
            "clip_engine": body.clip_engine if body.clip_engine in catalog.CLIP_ENGINES else "studio",
            "clip_cloud_model": cloud_video.model_id(body.clip_cloud_model)}


async def _clip_readiness(story: dict) -> dict:
    """Validate a clip-mode story's engine before charging/queuing. Returns {clips, eta_minutes, background}."""
    from pipeline import clip_engine, clip_plan
    from services import keys as _keys, studio_video
    plan = clip_plan(story, (story.get("script") or {}).get("chunks") or [])
    if not plan:
        return {"clips": 0, "eta_minutes": 0, "background": False}
    engine = clip_engine(story)
    if engine == "gemini_veo":
        vault = await _keys.load_for_owner(story.get("owner_id") or "")
        if not vault.get("GEMINI_API_KEY"):
            raise HTTPException(400, "Google Veo uses the story owner's own Gemini API key — add GEMINI_API_KEY in "
                                     "Settings → Integrations, or switch this story's clips to Local Studio")
        per = 3
    elif engine == "cloud":
        from services import cloud_video
        vault = await _keys.load_for_owner(story.get("owner_id") or "")
        if not cloud_video.resolve_key(vault)[0]:
            raise HTTPException(400, "Cloud clips need a fal.ai key — add FAL_KEY in Settings → API keys, "
                                     "or switch this story's clips to Local Studio")
        per = 2
    else:
        ok, msg = studio_video.check()
        if not ok:
            raise HTTPException(503, f"Local Studio clips unavailable: {msg}")
        per = studio_video.gpu_minutes_per_clip()
    eta = len(plan) * per
    return {"clips": len(plan), "engine": engine, "eta_minutes": eta, "background": eta >= 45}


@router.post("/stories/create")
async def create_story(body: CreateBody, request: Request):
    from script_parser import parse_scene_script
    from services.video_types import VIDEO_TYPES

    # Channel-first: if channel_key is provided, use that channel directly.
    # Otherwise fall back to the video_type template, creating vt-{type} on
    # first use.
    if body.channel_key:
        ch = await db.channels.find_one({"key": body.channel_key})
        if not ch:
            raise HTTPException(400, f"unknown channel_key: {body.channel_key}")
        cfg = {
            "name": ch.get("name") or body.channel_key,
            "audience": ch.get("target_audience") or "General",
            "language": ch.get("language") or "hi",
            "tone": ch.get("tone") or "",
            "voice": ch.get("voice") or "local:auto",
            "music_mood": ch.get("music_mood") or "devotional",
            "music_volume": ch.get("music_volume", 0.16),
            "safety_level": ch.get("safety_level") or "general",
            "is_kids": bool(ch.get("is_kids")),
            "style_prefix": ch.get("style_prefix") or "",
            "cta_text": ch.get("cta_text") or "",
        }
        skip_create = True
    else:
        cfg = VIDEO_TYPES.get(body.video_type)
        if not cfg:
            raise HTTPException(400, "unknown video_type")
        skip_create = False
    if not body.source_text.strip():
        raise HTTPException(400, "paste a script or prompt first")
    target = max(30, min(MAX_SECONDS, int(body.length_seconds or 90)))
    mode = catalog.mode(body.mode)
    key = f"vt-{body.video_type}"
    if skip_create:
        pass  # ch resolved from channel_key above
    else:
        ch = await db.channels.find_one({"key": key})
    if not skip_create and not ch:
        ch_doc = Channel(key=key, name=cfg["name"],
                         description=f"{cfg['name']} ({cfg['audience']}) — voice & music auto-selected",
                         language=cfg["language"], tone=cfg["tone"], voice=cfg["voice"],
                         music_mood=cfg["music_mood"], music_volume=cfg["music_volume"],
                         safety_level=cfg["safety_level"], is_kids=cfg["is_kids"],
                         style_prefix=cfg["style_prefix"], cta_text=cfg["cta_text"],
                         mode=mode, video_type=body.video_type)
        await db.channels.insert_one(ch_doc.to_mongo())
        ch = await db.channels.find_one({"key": key})
    owner_id = await optional_user_id(request)
    from services import render_opts
    preset = ((await db.users.find_one({"user_id": owner_id}, {"render_preset": 1})) or {}).get("render_preset") if owner_id else {}
    render = render_opts.sanitize({**(preset or {}), **render_opts.sanitize(body.render)})
    if render.get("voice", "").startswith("clone:") and not await db.voices.find_one(
            {"_id": render["voice"][6:], "owner_id": owner_id}):
        render.pop("voice")

    # ── Segment an existing script with the local CPU LLM ─────────────────────
    if body.create_mode == "segment":
        supplied_title = body.title.strip()
        story = Story(book_id=f"prompt-{utcnow().strftime('%Y%m%d-%H%M%S')}", channel_id=ch["_id"],
                      owner_id=owner_id,
                      title_hindi=supplied_title, title_english=supplied_title[:100],
                      source="Pasted script — LLM segmented", category=cfg["name"],
                      target_seconds=target, mode=mode, **_clip_fields(body, mode), render=render, template=_template_id(body),
                      source_text=body.source_text.strip()[:20000],
                      emotional_tone=cfg["tone"][:60], target_audience=cfg["audience"],
                      visual_style=cfg["style_prefix"][:120], estimated_length=f"{target}s",
                      status="scripting", stage="Queued for local CPU segmentation", script={})
        await db.stories.insert_one(story.to_mongo())
        job_id = await enqueue("script_segment", story.id,
                               f"Segment script: {supplied_title[:40] or story.id}")
        return {"story_id": story.id, "job_id": job_id, "imported": False, "segmented": True,
                "imported_segments": 0, "is_partial": False,
                "missing": {"voiceover": [], "visual": [], "video_prompt": []}}

    seeded = []
    if body.library_characters and owner_id:
        import re as _re
        async for c in db.characters.find({"_id": {"$in": body.library_characters[:8]}, "owner_id": owner_id}):
            cid = _re.sub(r"[^a-z0-9_]+", "_", c["name"].lower()).strip("_")[:30] or c["_id"]
            seeded.append({"id": cid, "name": c["name"], "description": c.get("description", ""), "library_id": c["_id"]})

    parsed = parse_scene_script(body.source_text)
    supplied_title = body.title.strip() or ((parsed or {}).get("title") or "")
    bible = ((parsed or {}).get("character_sheet") or "").strip()
    script_payload = {}
    if parsed:
        script_payload = {
            "chunks": parsed["chunks"],
            "production_notes": parsed["production_notes"],
            "imported_verbatim": True,
            "character_sheet": {"anchor": bible},
            "missing": parsed["missing"],
            "is_partial": parsed["is_partial"],
        }
    story = Story(book_id=f"prompt-{utcnow().strftime('%Y%m%d-%H%M%S')}", channel_id=ch["_id"],
                  owner_id=owner_id,
                  title_hindi=supplied_title, title_english=supplied_title[:100],
                  source="Pasted script / prompt", category=cfg["name"],
                  target_seconds=target, mode=mode, **_clip_fields(body, mode), render=render, template=_template_id(body),
                  source_text=body.source_text.strip()[:20000],
                  emotional_tone=cfg["tone"][:60], target_audience=cfg["audience"],
                  visual_style=cfg["style_prefix"][:120], estimated_length=f"{target}s",
                  status="script_ready" if parsed else "draft",
                  stage=(f"Loaded {len(parsed['chunks'])} supplied scenes"
                         + (" · gaps queued for AI fill" if parsed and parsed["is_partial"] else "")
                         if parsed else ""),
                  script=script_payload, characters=[] if parsed else seeded,
                  character_sheet={"anchor": bible, "text": bible, "locked": bool(bible),
                                   "visuals_stale": False, "version": 1} if parsed else {})
    await db.stories.insert_one(story.to_mongo())
    if parsed:
        from services import character_library
        await character_library.apply_to_story(story.id)
        return {"story_id": story.id, "job_id": None, "imported": True,
                "imported_segments": len(parsed["chunks"]),
                "is_partial": parsed["is_partial"],
                "missing": parsed["missing"]}
    job_id = await enqueue("script", story.id, f"Script: {supplied_title[:40] or story.id}")
    return {"story_id": story.id, "job_id": job_id, "imported": False, "imported_segments": 0,
            "is_partial": False, "missing": {"voiceover": [], "visual": [], "video_prompt": []}}


@router.get("/video-types")
async def video_types():
    from services.video_types import VIDEO_TYPES
    return [{"key": k, **v} for k, v in VIDEO_TYPES.items()]


class ScriptPatchBody(BaseModel):
    chunks: List[dict]


@router.patch("/stories/{story_id}/script")
async def patch_script(story_id: str, body: ScriptPatchBody, request: Request):
    s = await _owned_story(request, story_id)
    if s["status"] == "rendering":
        raise HTTPException(409, "pipeline busy — wait for the render to finish")
    chunks = (s.get("script") or {}).get("chunks") or []
    changed = set()
    for edit in body.chunks:
        if not isinstance(edit, dict):
            continue
        try:
            idx = int(edit.get("index", -1))
        except (TypeError, ValueError):
            continue
        if 0 <= idx < len(chunks):
            for k in ("voiceover", "visual", "video_prompt", "camera", "emotion"):
                if edit.get(k) is not None:
                    chunks[idx][k] = str(edit[k])[:2000]
                    changed.add(idx)
    for i in changed:  # invalidate caches so re-render picks up edits
        for sub, ext in (("audio", "mp3"), ("frames", "png")):
            (MEDIA_ROOT / sub / story_id / f"{i:02d}.{ext}").unlink(missing_ok=True)
        (MEDIA_ROOT / "clips" / story_id / f"{i:02d}.mp4").unlink(missing_ok=True)
    s["script"]["chunks"] = chunks
    await db.stories.update_one({"_id": story_id}, {"$set": {
        "script": s["script"],
        "status": "edits_requested" if changed else s.get("status", "script_ready"),
        "stage": "Edits saved — ready to re-render" if changed else s.get("stage", "Script ready"),
        "updated_at": utcnow()}})
    return {"ok": True, "edited": sorted(changed)}


class ConfigBody(BaseModel):
    mode: Optional[str] = None
    target_seconds: Optional[int] = None
    clip_coverage: Optional[str] = None
    clip_engine: Optional[str] = None
    clip_scenes: Optional[List[int]] = None
    clip_cloud_model: Optional[str] = None


@router.put("/stories/{story_id}/config")
async def story_config(story_id: str, body: ConfigBody, request: Request):
    import shutil

    s = await _owned_story(request, story_id)
    if s["status"] == "rendering":
        raise HTTPException(409, "pipeline busy")
    patch = {}
    if body.mode in catalog.MODES and body.mode != s.get("mode"):
        # mode switch invalidates AI clips (slide mode ignores them, clip mode needs fresh ones)
        clips_dir = MEDIA_ROOT / "clips" / story_id
        if clips_dir.exists():
            shutil.rmtree(clips_dir, ignore_errors=True)
        if "stock" in (body.mode, s.get("mode")):  # stock frames are stills of footage, not generated scenes
            shutil.rmtree(MEDIA_ROOT / "frames" / story_id, ignore_errors=True)
            patch["media.stock"] = {}
        patch["mode"] = body.mode
    from services import cloud_video
    for field, allowed in (("clip_coverage", catalog.CLIP_COVERAGES), ("clip_engine", catalog.CLIP_ENGINES),
                           ("clip_cloud_model", tuple(cloud_video.MODELS))):
        val = getattr(body, field)
        if val in allowed and val != s.get(field):
            patch[field] = val
            if field in ("clip_engine", "clip_cloud_model"):  # clips from another engine/model must not be reused
                shutil.rmtree(MEDIA_ROOT / "clips" / story_id, ignore_errors=True)
    max_scenes, max_seconds = story_limits(s)
    if body.clip_scenes is not None:
        n = len((s.get("script") or {}).get("chunks") or [])
        patch["clip_scenes"] = sorted({int(i) for i in body.clip_scenes if 0 <= int(i) < n})[:max_scenes]
    if body.target_seconds is not None:
        patch["target_seconds"] = max(30, min(max_seconds, int(body.target_seconds)))
    if patch:
        patch["updated_at"] = utcnow()
        await db.stories.update_one({"_id": story_id}, {"$set": patch})
    return {"ok": True, **patch}


class CharacterSheetBody(BaseModel):
    anchor: str


@router.patch("/stories/{story_id}/character-sheet")
async def update_character_sheet(story_id: str, body: CharacterSheetBody, request: Request):
    story = await _owned_story(request, story_id)
    if story.get("status") == "rendering":
        raise HTTPException(409, "pipeline busy — wait for the render to finish")
    anchor = body.anchor.strip()
    if len(anchor) < 80:
        raise HTTPException(400, "consistency sheet must be at least 80 characters")
    anchor = anchor[:12000]

    script = story.get("script") or {}
    script_sheet = script.get("character_sheet") or {}
    script["character_sheet"] = {**script_sheet, "anchor": anchor}
    version = int((story.get("character_sheet") or {}).get("version") or 0) + 1
    sheet = {"anchor": anchor, "text": anchor, "locked": True, "visuals_stale": True, "version": version,
             "updated_at": utcnow().isoformat()}
    await db.stories.update_one({"_id": story_id}, {"$set": {
        "character_sheet": sheet,
        "script": script,
        "status": "edits_requested",
        "stage": "Consistency sheet saved — all visuals will regenerate",
        "updated_at": utcnow(),
    }})
    return {"ok": True, "character_sheet": sheet, "invalidated": ["character_reference", "frames", "clips"]}


class ReviewBody(BaseModel):
    action: str  # approve | reject | request_edits
    notes: str = ""
    owner_override: bool = False
    viewed_file: str = ""
    accept_qc: bool = False  # approve although character QC flagged scenes (the reviewer checked them by eye)


@router.post("/stories/{story_id}/review")
async def review(story_id: str, body: ReviewBody, request: Request):
    s = await _owned_story(request, story_id)
    override = body.action == "approve" and body.owner_override
    if override:
        uid = (await _current_user(request)).get("user_id")
        if not uid or uid != s.get("owner_id"):
            raise HTTPException(403, "Only the story owner can override review findings")
    edition = None
    if body.action == "approve":
        from services.full_story_short import approval_edition
        try:
            edition = await approval_edition(s, body.viewed_file)
        except ValueError as exc:
            raise HTTPException(412, str(exc)) from exc
        m = s.get("media") or {}
        q = m.get("quality") or {}
        if edition and (not s.get("owner_id") or (await _current_user(request)).get("user_id") != s["owner_id"]):
            raise HTTPException(403, "Only the story owner can choose its release")
        if not m.get("final"):
            raise HTTPException(409, "Render a video before approving it")
        if not override:
            if await db.jobs.count_documents({"ref_id": story_id, "status": {"$in": ["queued", "running"]}}):
                raise HTTPException(409, "This video has unfinished jobs. A later render will require review again.")
            if s.get("status") != "in_review" or m.get("final_stale") or not q.get("ok") or q.get("final") != m["final"]:
                raise HTTPException(409, "The current cut has outstanding verification or review findings.")
    if body.action == "request_edits":
        # removed 2026-10-27 (owner): a free-text note let a model choose which scenes and fields to rewrite — on Yayati
        # it rewrote 8 unrelated scenes and deleted their media mid-render. Scene fixes go through the segment director.
        raise HTTPException(410, "Request Edits was removed — use the director on the segment you want to change")
    mapping = {"approve": "approved", "reject": "rejected", "request_edits": "edits_requested"}
    if body.action not in mapping:
        raise HTTPException(400, "action must be approve|reject|request_edits")
    if body.action == "request_edits" and not body.notes.strip():
        raise HTTPException(400, "edit notes are required")
    failed = sorted(int(k) + 1 for k, v in ((s.get("media") or {}).get("frame_qc") or {}).items()
                    if isinstance(v, dict) and not v.get("ok", True))
    if body.action == "approve" and failed and not (body.accept_qc or override):
        raise HTTPException(409, f"Character QC still flags scene {', '.join(map(str, failed))}. Regenerate those scene "
                                 "images, or confirm you checked them and approve anyway.")
    stage = {"approve": "Ready for upload", "reject": "Rejected",
             "request_edits": "Edit request queued"}[body.action]
    criteria = {"_id": story_id}
    if edition:
        criteria.update({"status": "in_review", "media.review_edition": m["review_edition"], "media.final": edition["source"],
                         "media.final_stale": {"$ne": True}, "media.quality.ok": True,
                         "media.quality.final": edition["source"], "media.approved_edition": {"$exists": False}})
    updated = await db.stories.update_one(
        criteria,
        {"$set": {"status": mapping[body.action], "review_notes": body.notes,
                  "stage": stage, "updated_at": utcnow(),
                  **({"media.approved_edition": edition} if edition else {}),
                  # the daily upload goes oldest approval first (services/daily_publish.py)
                  **({"approved_at": utcnow()} if body.action == "approve" else {}),
                  **({"owner_approval": {"by": uid, "at": utcnow(), "final": m["final"],
                                       "blocking": q.get("blocking", []), "scenes": failed}} if override else {}),
                  **({"qc_override": {"scenes": failed, "at": utcnow()}} if body.action == "approve" and failed else {})}})
    if edition and not updated.matched_count:
        raise HTTPException(412, "The release changed during approval. Refresh and review it again.")
    job_id = None
    if body.action == "request_edits":
        job_id = await enqueue("edit_request", story_id, "Apply requested story edits",
                               payload={"notes": body.notes.strip()})
    response = await get_story(story_id, request)
    if isinstance(response, dict):
        response["edit_job_id"] = job_id
    return response


# ---------- jobs & dashboard ----------
async def _visible_story_ids(request: Request) -> Optional[set]:
    """Return the set of story IDs the caller can see, or ``None`` for admins."""
    user = await _current_user(request)
    if user.get("is_admin"):
        return None
    uid = user.get("user_id") or ""
    ids: set[str] = set()
    async for s in db.stories.find({"owner_id": uid}, {"_id": 1}):
        ids.add(s["_id"])
    return ids


@router.get("/jobs")
async def list_jobs(request: Request, limit: int = 30):
    ids = await _visible_story_ids(request)
    filt: dict = {} if ids is None else {"$or": [
        {"ref_id": {"$in": list(ids)}},
        {"ref_id": "system"},
    ]}
    out = []
    async for j in db.jobs.find(filt).sort("created_at", -1).limit(min(limit, 100)):
        d = fix(dict(j))
        for f in ("created_at", "started_at", "finished_at"):
            if isinstance(d.get(f), datetime):
                d[f] = d[f].isoformat()
        out.append(d)
    return out


@router.get("/stories/{story_id}/production-jobs")
async def story_production_jobs(story_id: str, request: Request):
    from job_queue import RENDER_JOBS

    await _owned_story(request, story_id)
    query = {"ref_id": story_id, "type": {"$in": [*RENDER_JOBS, "audit_recheck"]}}
    projection = {"type": 1, "status": 1, "stage": 1, "error": 1, "progress": 1}
    jobs = []
    for statuses in ({"$in": ["running", "queued"]}, {"$nin": ["running", "queued"]}):
        cursor = db.jobs.find({**query, "status": statuses}, projection).sort("created_at", -1).limit(6)
        jobs.extend([fix(dict(j)) async for j in cursor])
    return jobs


@router.get("/dashboard")
async def dashboard(request: Request):
    story_filter = await _owner_filter(request)
    ids = await _visible_story_ids(request)
    if ids is None:
        jobs_filter: dict = {}
    else:
        jobs_filter = {"$or": [{"ref_id": {"$in": list(ids)}}, {"ref_id": "system"}]}

    status_counts = {}
    async for s in db.stories.find(story_filter, {"status": 1}):
        status_counts[s["status"]] = status_counts.get(s["status"], 0) + 1

    pipeline_t = [
        {"$match": story_filter} if story_filter else {"$match": {}},
        {"$group": {"_id": None, "llm": {"$sum": "$cost.llm"}, "tts": {"$sum": "$cost.tts"},
                    "image": {"$sum": "$cost.image"}, "total": {"$sum": "$cost.total"},
                    "n": {"$sum": 1},
                    "produced": {"$sum": {"$cond": [
                        {"$in": ["$status", ["in_review", "approved", "edits_requested"]]},
                        1, 0]}}}}]
    agg = await db.stories.aggregate(pipeline_t).to_list(1)
    cost = agg[0] if agg else {"llm": 0, "tts": 0, "image": 0, "total": 0, "n": 0, "produced": 0}
    avg = round(cost["total"] / cost["produced"], 3) if cost["produced"] else 0
    jobs = []
    async for j in db.jobs.find(jobs_filter).sort("created_at", -1).limit(25):
        d = fix(dict(j))
        for f in ("created_at", "started_at", "finished_at"):
            if isinstance(d.get(f), datetime):
                d[f] = d[f].isoformat()
        jobs.append(d)

    job_counts = {}
    async for j in db.jobs.find(jobs_filter, {"status": 1}):
        job_counts[j["status"]] = job_counts.get(j["status"], 0) + 1

    beat_coverage = {"hook": 0, "story": 0, "twist": 0, "climax": 0, "action": 0, "lesson": 0}
    async for s in db.stories.find({**story_filter, "script.chunks": {"$exists": True, "$ne": []}},
                                   {"script.chunks.beat": 1}):
        seen = {c.get("beat") for c in s.get("script", {}).get("chunks", []) if isinstance(c, dict)}
        for b in beat_coverage:
            if b in seen:
                beat_coverage[b] += 1

    recent = []
    async for s in db.stories.find(story_filter).sort("updated_at", -1).limit(8):
        recent.append(Story.from_mongo(s).model_dump())

    return {
        "status_counts": status_counts,
        "cost": {"llm": round(cost["llm"], 3), "tts": round(cost["tts"], 3),
                 "image": round(cost["image"], 3), "total": round(cost["total"], 3),
                 "avg_per_video": avg, "videos_produced": cost["produced"], "n": cost["n"]},
        "beat_coverage": beat_coverage,
        "queue": {"depth": await db.jobs.count_documents({**jobs_filter, "status": "queued"}),
                  "active": HEARTBEAT["active"],
                  "workers": HEARTBEAT["workers"],
                  "paused": QUEUE_PAUSED["paused"],
                  "last_beat": HEARTBEAT["last_beat"].isoformat() if HEARTBEAT["last_beat"] else None,
                  "job_counts": job_counts},
        "jobs": jobs,
        "recent_stories": recent,
    }


# ---------- bulk curation ----------
@router.post("/books/{book_id}/script-all")
async def script_all(book_id: str, request: Request):
    await _owned_book(request, book_id)
    n = 0
    async for s in db.stories.find({"book_id": book_id, "status": "draft"}, {"_id": 1, "title_english": 1}):
        await enqueue("script", s["_id"], f"Script: {s.get('title_english', '')[:40]}")
        n += 1
    if n == 0:
        raise HTTPException(409, "no draft stories left to script")
    return {"queued": n}


class BatchBody(BaseModel):
    ids: List[str]


@router.post("/stories/batch-produce")
async def batch_produce(body: BatchBody, request: Request):
    owner_filter = await _owner_filter(request)
    queued, short = [], None
    for sid in body.ids[:30]:
        s = await db.stories.find_one({"_id": sid, **owner_filter})
        if not s or not s.get("script", {}).get("chunks"):
            continue
        if s["status"] in ("rendering",) or await _active_render(sid):
            continue
        try:
            await _clip_readiness(s)
        except HTTPException:
            continue  # clip engine not ready for this story; produce it individually to see why
        try:
            res = await _reserve(s)
        except HTTPException as e:
            if e.status_code != 402:
                raise
            short = e.detail
            break
        await db.stories.update_one({"_id": sid}, {"$set": {"status": "rendering", "stage": "Queued", "error": ""}})
        if await _enqueue_produce(sid, f"Produce: {s.get('title_english') or s.get('title_hindi', sid)[:40]}", res):
            queued.append(sid)
    if not queued:
        if short:
            raise HTTPException(402, short)
        raise HTTPException(409, "no script-ready stories in selection")
    return {"queued": len(queued), "insufficient_tokens": short}


# ---------- publishing ----------
class PublishBody(BaseModel):
    platform: str  # youtube | instagram | facebook


@router.post("/stories/{story_id}/publish")
async def publish_story(story_id: str, body: PublishBody, request: Request):
    story = await _owned_story(request, story_id)
    if body.platform not in ("youtube", "instagram", "facebook"):
        raise HTTPException(400, "platform must be youtube|instagram|facebook")
    from services import social_accounts
    status = social_accounts.public(await social_accounts.load(story.get("owner_id") or ""))
    if not status[body.platform]["connected"]:
        whose = "your" if story.get("owner_id") == await optional_user_id(request) else "the story owner's"
        raise HTTPException(400, f"Connect {whose} {platform_label(body.platform)} account in Settings → Integrations first")
    job_id = await enqueue("publish", story_id, f"Publish to {platform_label(body.platform)}",
                           payload={"platform": body.platform})
    return {"job_id": job_id}


def platform_label(p):
    return {"youtube": "YouTube", "instagram": "Instagram Reels", "facebook": "Facebook Page"}.get(p, p)


@router.get("/social/credentials")
async def social_credentials(request: Request):
    """The signed-in account's own YouTube / Instagram link status (no secrets)."""
    from services import social, social_accounts
    uid = await optional_user_id(request)
    doc = await social_accounts.load(uid)
    tok = social.bind(social_accounts.creds_from(doc))   # the account's own Google client counts as "set up"
    try:
        st = social.cred_status()
    finally:
        social.unbind(tok)
    return {**st, "accounts": social_accounts.public(doc)}


@router.delete("/social/youtube")
async def disconnect_youtube(request: Request):
    from services import social_accounts
    uid = await optional_user_id(request)
    if not uid:
        raise HTTPException(401, "sign in first")
    await social_accounts.clear(uid, "youtube")
    return {"connected": False}


@router.get("/social/comments")
async def social_comments(request: Request):
    out = []
    async for c in db.social_comments.find(await _owner_filter(request)).sort("created_at", -1).limit(80):
        d = fix(dict(c))
        if isinstance(d.get("created_at"), datetime):
            d["created_at"] = d["created_at"].isoformat()
        out.append(d)
    return out


class ReplyBody(BaseModel):
    text: str


@router.post("/social/comments/{comment_id}/reply")
async def manual_reply(comment_id: str, body: ReplyBody, request: Request):
    doc = await db.social_comments.find_one({"comment_id": comment_id, **(await _owner_filter(request))})
    if not doc:
        raise HTTPException(404, "comment not tracked")
    from services import social, social_accounts
    # Reply from the channel the comment was posted on (its owner's account).
    tok = await social_accounts.bind_owner(doc.get("owner_id") or "")
    try:
        if doc["platform"] == "youtube":
            social.yt_reply(comment_id, body.text)
        else:
            social.ig_reply(comment_id, body.text)
    except Exception as e:
        raise HTTPException(502, f"reply failed: {str(e)[:200]}")
    finally:
        social.unbind(tok)
    await db.social_comments.update_one(
        {"comment_id": comment_id},
        {"$set": {"reply_text": body.text, "posted": True, "handled": True,
                  "triage.action": "manual_reply", "triage.needs_reply": True}})
    return {"ok": True}


@router.post("/social/engagement/sync")
async def engagement_sync():
    job_id = await enqueue("engagement", "system", "Manual engagement sync")
    return {"job_id": job_id}


# ---------- per-user API key vault ----------
# Each account keeps its own provider keys — completely isolated from other users.
# PROVIDER_KEYS is the authoritative list; keys outside it are silently ignored.
from services.keys import PROVIDER_KEYS as _PROVIDER_KEYS

# Keep backwards compat alias used by server.py _load_key_vault
ALLOWED_VAULT_KEYS = set(_PROVIDER_KEYS) | {
    "YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN",
    "INSTAGRAM_ACCESS_TOKEN", "INSTAGRAM_USER_ID",
}

KEY_LABELS = {
    "OPENAI_API_KEY":         "OpenAI — DALL·E / GPT image generation",
    "GEMINI_API_KEY":         "Google Gemini — Veo video, image generation, TTS",
    "FAL_KEY":                "fal.ai — FLUX / SDXL images, Wan video clips",
    "REPLICATE_API_TOKEN":    "Replicate — FLUX images, Wan 2.1 clips",
    "HF_TOKEN":               "Hugging Face — free hosted image / text APIs",
    "STABILITY_API_KEY":      "Stability AI — Stable Image Core / SD3.5",
    "PEXELS_API_KEY":         "Pexels — free real photos & video clips",
    "STUDIO_API_TOKEN":       "Studio HTTP API token (future remote worker)",
}


@router.get("/settings/api-keys")
async def get_api_keys(request: Request):
    """Return the signed-in account's configured key names (values never returned)."""
    uid = getattr(request.state, "user_id", None) or await optional_user_id(request)
    from services import keys as _keys
    if uid:
        configured = await _keys.configured_for_owner(uid)
    else:
        # Unauthenticated: show env-level status (admin convenience)
        configured = {k: bool((os.environ.get(k) or "").strip()) for k in _PROVIDER_KEYS}
    return {
        k: {
            "set":   configured.get(k, False),
            "label": KEY_LABELS.get(k, k),
            "hint":  "configured" if configured.get(k) else "",
        }
        for k in sorted(_PROVIDER_KEYS)
    }


class KeysBody(BaseModel):
    values: dict


@router.put("/settings/api-keys")
async def save_api_keys(body: KeysBody, request: Request):
    """Save provider keys into the signed-in account's vault."""
    from services import keys as _keys, social
    uid = getattr(request.state, "user_id", None) or await optional_user_id(request)
    if not uid:
        raise HTTPException(401, "sign in to save API keys")
    saved = await _keys.save_for_owner(uid, body.values or {})
    if saved:
        # Reload active context so the current request sees the new keys
        vals = await _keys.load_for_owner(uid)
        _keys.set_active(vals)
        from services.generation import reset_provider_health
        reset_provider_health()
    return {"saved": saved}


@router.delete("/settings/api-keys/{name}")
async def delete_api_key(name: str, request: Request):
    """Wipe one provider key from the signed-in account's vault."""
    from services import keys as _keys, social
    if name not in _PROVIDER_KEYS:
        raise HTTPException(400, "unknown key")
    uid = getattr(request.state, "user_id", None) or await optional_user_id(request)
    if not uid:
        raise HTTPException(401, "sign in to clear API keys")
    await _keys.clear_for_owner(uid, name)
    from services.generation import reset_provider_health
    reset_provider_health()
    return {"cleared": name}


async def _require_uid(request: Request) -> str:
    uid = await optional_user_id(request)
    if not uid:
        raise HTTPException(401, "sign in first")
    return uid


@router.get("/settings/instagram")
async def get_ig_settings(request: Request):
    """The signed-in account's own Instagram link."""
    from services import social, social_accounts
    doc = await social_accounts.load(await _require_uid(request))
    out = social_accounts.public(doc)["instagram"]
    if out["connected"]:
        ig = doc["instagram"]
        try:
            out["username"] = await asyncio.to_thread(social.ig_validate, ig["access_token"], ig["user_id"])
        except Exception as e:
            out["error"] = f"token check failed: {str(e)[:140]}"
    return out


class InstagramCredsBody(BaseModel):
    access_token: str
    user_id: str


@router.put("/settings/instagram")
async def save_ig_settings(body: InstagramCredsBody, request: Request):
    from services import social, social_accounts
    owner = await _require_uid(request)
    token, uid = body.access_token.strip(), body.user_id.strip()
    if not token or not uid:
        raise HTTPException(400, "access_token and user_id are required")
    try:
        username = await asyncio.to_thread(social.ig_validate, token, uid)
    except Exception as e:
        raise HTTPException(400, f"Instagram rejected these credentials: {str(e)[:200]}")
    await social_accounts.save_instagram(owner, token, uid, username)
    return {"connected": True, "username": username, "user_id": uid}


@router.delete("/settings/instagram")
async def delete_ig_settings(request: Request):
    from services import social_accounts
    await social_accounts.clear(await _require_uid(request), "instagram")
    return {"connected": False}


@router.get("/settings/facebook")
async def get_fb_settings(request: Request):
    """The signed-in account's own Facebook Page link (the Page linked to its Instagram account)."""
    from services import social, social_accounts
    doc = await social_accounts.load(await _require_uid(request))
    out = social_accounts.public(doc)["facebook"]
    if out["connected"]:
        fb = doc["facebook"]
        try:
            out["page_name"] = await asyncio.to_thread(social.fb_validate, fb["page_id"], fb["page_token"])
        except Exception as e:
            out["error"] = f"token check failed: {str(e)[:140]}"
    out["required_permissions"] = list(social.FB_PAGE_SCOPES)
    return out


class FacebookCredsBody(BaseModel):
    access_token: str = ""   # empty → reuse the Instagram token (same Meta login)
    page_id: str = ""        # empty → the Page linked to the connected Instagram account


@router.put("/settings/facebook")
async def save_fb_settings(body: FacebookCredsBody, request: Request):
    from services import social, social_accounts
    owner = await _require_uid(request)
    doc = await social_accounts.load(owner)
    ig = doc.get("instagram") or {}
    token = body.access_token.strip() or ig.get("access_token", "")
    if not token:
        raise HTTPException(400, "paste a Facebook access token (or connect Instagram first to reuse its token)")
    try:
        page = await asyncio.to_thread(social.fb_find_page, token, ig.get("user_id", ""), body.page_id.strip())
        name = await asyncio.to_thread(social.fb_validate, page["page_id"], page["page_token"])
    except Exception as e:
        raise HTTPException(400, f"Facebook: {str(e)[:300]}")
    await social_accounts.save_facebook(owner, page["page_id"], page["page_token"], name or page["name"])
    return {"connected": True, "page_id": page["page_id"], "page_name": name or page["name"]}


@router.delete("/settings/facebook")
async def delete_fb_settings(request: Request):
    from services import social_accounts
    await social_accounts.clear(await _require_uid(request), "facebook")
    return {"connected": False}


# ---------- news desk ----------
@router.post("/news/fetch")
async def news_fetch():
    job_id = await enqueue("news", "system", "Fetch & triage daily news")
    return {"job_id": job_id}


@router.get("/news/items")
async def news_items(request: Request):
    out = []
    q = {"policy": {"$ne": {}}, **(await _owner_filter(request))}
    async for s in db.stories.find(q).sort("created_at", -1).limit(60):
        out.append(Story.from_mongo(s).model_dump())
    return out


@router.get("/social/youtube/auth-url")
async def yt_auth_url(request: Request):
    """Google consent URL for the signed-in account to link ITS OWN YouTube channel."""
    from services import social, social_accounts
    uid = await _require_uid(request)
    app = social_accounts.app_of(await social_accounts.load(uid))   # the account's own Google client, if any
    if app["yt_client_id"] and not app["yt_client_secret"]:
        raise HTTPException(400, "This account's own Google OAuth client has no client secret yet — add it in "
                                 "Settings → Integrations (Google Cloud Console → Credentials → the client → Client secret)")
    if not all(social.yt_app(app)):
        raise HTTPException(400, "No Google OAuth client: set this account's own client (Settings → Integrations) "
                                 "or YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET in backend/.env")
    base = (os.environ.get("PUBLIC_BASE_URL") or os.environ.get("REACT_APP_BACKEND_URL") or "").rstrip("/")
    state = await social_accounts.new_oauth_state(uid)
    return {"auth_url": social.youtube_auth_url(f"{base}/api/oauth/callback", state, app),
            "redirect_uri": f"{base}/api/oauth/callback",
            "note": "Add this redirect URI in Google Cloud Console > Credentials > your OAuth client, then open auth_url, approve, and the refresh token is saved automatically"}


@router.get("/social/drive/auth-url")
async def drive_auth_url(request: Request):
    from services import social, social_accounts
    uid = await _require_uid(request)
    app = social_accounts.app_of(await social_accounts.load(uid))
    dedicated = bool(os.environ.get("DRIVE_CLIENT_ID", "").strip() and os.environ.get("DRIVE_CLIENT_SECRET", "").strip())
    if not dedicated and app["yt_client_id"] and not app["yt_client_secret"]:
        raise HTTPException(400, "Add the OAuth client secret in Settings → Integrations before connecting Drive")
    if not all(social.drive_app(app)):
        raise HTTPException(400, "Configure a Google OAuth client in Settings → Integrations first")
    base = (os.environ.get("PUBLIC_BASE_URL") or os.environ.get("REACT_APP_BACKEND_URL") or "").rstrip("/")
    state = await social_accounts.new_oauth_state(uid)
    return {"auth_url": social.drive_auth_url(f"{base}/api/oauth/drive/callback", state, app)}


@router.delete("/social/drive")
async def disconnect_drive(request: Request):
    uid = await _require_uid(request)
    await db.social_accounts.update_one({"_id": uid}, {"$unset": {"drive": ""}})
    return {"connected": False}


class YouTubeAppBody(BaseModel):
    client_id: str
    client_secret: Optional[str] = None


@router.put("/social/youtube-app")
async def set_own_youtube_app(body: YouTubeAppBody, request: Request):
    """The signed-in account links its channel through ITS OWN Google OAuth client (its Google Cloud project)."""
    from services import social_accounts
    uid = await _require_uid(request)
    cid = body.client_id.strip()
    if not cid.endswith(".apps.googleusercontent.com"):
        raise HTTPException(400, "a Google OAuth client ID ends with .apps.googleusercontent.com")
    await social_accounts.set_youtube_app(uid, cid, body.client_secret)
    return social_accounts.public(await social_accounts.load(uid))


@router.delete("/social/youtube-app")
async def clear_own_youtube_app(request: Request):
    from services import social_accounts
    uid = await _require_uid(request)
    await db.social_accounts.update_one({"_id": uid}, {"$unset": {"youtube_app": "", "youtube": ""}})
    return social_accounts.public(await social_accounts.load(uid))


# ---------- shared library: the admin's approved videos, published by other accounts to THEIR channels ----------
SHARED_KEY = "shared_library"


async def _shared_grant(uid: str) -> bool:
    doc = await db.settings.find_one({"key": SHARED_KEY}) or {}
    return uid in (doc.get("user_ids") or [])


async def _admin_owner_ids() -> list:
    from auth import admin_emails
    return [u["user_id"] async for u in db.users.find({"$or": [{"role": "admin"}, {"email": {"$in": list(admin_emails())}}]},
                                                      {"user_id": 1}) if u.get("user_id")]


@router.get("/shared/videos")
async def shared_videos(request: Request):
    """Approved videos made in the admin account, for accounts the admin has granted access (owner 2026-10-25)."""
    uid = await _require_uid(request)
    if not await _shared_grant(uid):
        return {"granted": False, "videos": []}
    out = []
    async for s in db.stories.find({"owner_id": {"$in": await _admin_owner_ids()}, "status": {"$in": ["approved", "published"]},
                                    "media.final": {"$exists": True}},
                                   {"title_english": 1, "title_hindi": 1, "metadata": 1, "media.final": 1, "media.thumbnail": 1,
                                    "media.duration_sec": 1, "media.aspect": 1, "media.approved_edition": 1, "publish_by": 1, "updated_at": 1}
                                   ).sort("updated_at", -1).limit(200):
        edition = (s.get("media") or {}).get("approved_edition") or {}
        out.append({"id": s["_id"], "title": (s.get("metadata") or {}).get("title") or s.get("title_english") or s.get("title_hindi"),
                    "final": edition.get("file") or (s.get("media") or {}).get("final"), "thumbnail": (s.get("media") or {}).get("thumbnail"),
                    "duration_sec": edition.get("duration_sec") or (s.get("media") or {}).get("duration_sec"),
                    "aspect": "9:16" if edition.get("kind") == "short" else (s.get("media") or {}).get("aspect"),
                    "published": ((s.get("publish_by") or {}).get(uid) or {})})
    return {"granted": True, "videos": out}


@router.post("/shared/videos/{story_id}/publish")
async def publish_shared(story_id: str, body: PublishBody, request: Request):
    """Publish a shared admin video to the CALLER's own linked channel (never the admin's)."""
    from services import social_accounts
    uid = await _require_uid(request)
    if not await _shared_grant(uid):
        raise HTTPException(403, "the admin has not shared the video library with this account")
    s = await db.stories.find_one({"_id": story_id, "owner_id": {"$in": await _admin_owner_ids()},
                                   "status": {"$in": ["approved", "published"]}}, {"_id": 1})
    if not s:
        raise HTTPException(404, "video not found or not approved")
    if body.platform not in ("youtube", "instagram", "facebook"):
        raise HTTPException(400, "platform must be youtube|instagram|facebook")
    if not social_accounts.public(await social_accounts.load(uid))[body.platform]["connected"]:
        raise HTTPException(400, f"Connect your {platform_label(body.platform)} account in Settings → Integrations first")
    job_id = await enqueue("publish", story_id, f"Publish (shared) to {platform_label(body.platform)}",
                           payload={"platform": body.platform, "publisher_id": uid})
    return {"job_id": job_id}


@router.get("/oauth/callback")
async def oauth_callback(code: str = None, error: str = None, state: str = ""):
    from html import escape
    from fastapi.responses import HTMLResponse, RedirectResponse
    from services import social, social_accounts
    if error:
        return HTMLResponse(f"<h3>OAuth failed: {escape(error)}</h3>", status_code=400)
    uid = await social_accounts.pop_oauth_state(state)
    if not uid:
        return HTMLResponse("<h3 style='font-family:sans-serif'>This YouTube connect link expired or was already used — "
                            "start again from Settings → Integrations.</h3>", status_code=400)
    base = (os.environ.get("PUBLIC_BASE_URL") or os.environ.get("REACT_APP_BACKEND_URL") or "").rstrip("/")
    try:
        app = social_accounts.app_of(await social_accounts.load(uid))
        refresh = await asyncio.to_thread(social.youtube_exchange_code, code, f"{base}/api/oauth/callback", app)
        tok = social.bind({"yt_refresh": refresh, **app})
        try:
            channel = await asyncio.to_thread(social.yt_channel_info)
        finally:
            social.unbind(tok)
        if not channel:
            raise RuntimeError("this Google account has no YouTube channel — create one at youtube.com first")
        await social_accounts.save_youtube(uid, refresh, channel)
        print(f"[social] {uid} linked YouTube channel {channel.get('title')!r}", flush=True)
        return RedirectResponse("/settings?youtube=connected", status_code=303)
    except Exception as e:
        return HTMLResponse(f"<h3 style='font-family:sans-serif'>YouTube connect failed: {escape(str(e)[:300])}</h3>", status_code=400)


@router.get("/oauth/drive/callback")
async def drive_oauth_callback(code: str = None, error: str = None, state: str = ""):
    from html import escape
    from fastapi.responses import HTMLResponse, RedirectResponse
    from services import social, social_accounts
    if error:
        return HTMLResponse(f"<h3>Google Drive authorization failed: {escape(error)}</h3>", status_code=400)
    uid = await social_accounts.pop_oauth_state(state)
    if not uid:
        return HTMLResponse("<h3>This Drive connection link expired. Start again from Settings → Integrations.</h3>",
                            status_code=400)
    base = (os.environ.get("PUBLIC_BASE_URL") or os.environ.get("REACT_APP_BACKEND_URL") or "").rstrip("/")
    try:
        app = social_accounts.app_of(await social_accounts.load(uid))
        refresh = await asyncio.to_thread(
            social.drive_exchange_code, code, f"{base}/api/oauth/drive/callback", app)
        await social_accounts.save_drive(uid, refresh)
        return RedirectResponse("/settings?drive=connected", status_code=303)
    except Exception as exc:
        return HTMLResponse(f"<h3>Google Drive connect failed: {escape(str(exc)[:300])}</h3>", status_code=400)


@router.get("/router-status")
async def router_status():
    from services import router
    return router.status()


@router.get("/media-health")
async def media_health():
    return {"media_root": str(MEDIA_ROOT), "exists": MEDIA_ROOT.exists()}


# ---------- stitch my own media ----------
STITCH_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
STITCH_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".avi", ".m4v"}
STITCH_MAX_FILE = 150 * 1024 * 1024
STITCH_MAX_TOTAL = 250 * 1024 * 1024


@router.post("/stitch/upload")
async def stitch_upload(file: UploadFile = File(...)):
    import uuid

    ext = Path(file.filename or "").suffix.lower()
    if ext not in (STITCH_IMAGE_EXTS | STITCH_VIDEO_EXTS):
        raise HTTPException(400, "file must be an image (jpg/png/webp) or video (mp4/mov/webm/avi)")
    data = await file.read()
    if len(data) > STITCH_MAX_FILE:
        raise HTTPException(400, "file too large (max 150MB)")
    media_id = uuid.uuid4().hex[:16]
    dst = MEDIA_ROOT / "stitch" / f"{media_id}{ext}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    kind = "video" if ext in STITCH_VIDEO_EXTS else "image"
    from services import media, storage
    try:  # keep a second copy in the storage dir so the media dir isn't the only one
        storage.put_object(f"{storage.APP_NAME}/stitch/{media_id}{ext}", data,
                           "video/mp4" if kind == "video" else "image/jpeg")
    except Exception as e:
        print(f"[stitch] storage copy failed (keeping local copy): {str(e)[:120]}", flush=True)
    return {"media_id": media_id, "kind": kind, "size": len(data),
            "duration": round(media.ffprobe_duration(dst), 2) if kind == "video" else None}


class StitchItemIn(BaseModel):
    media_id: str
    narration: str = ""
    duration: Optional[float] = None


class StitchBody(BaseModel):
    title: str = ""
    video_type: str = "mythology_moral"
    channel_key: str = ""
    items: List[StitchItemIn]
    music: bool = True
    endcard: bool = True
    beat_sync: bool = True


@router.post("/stitch")
async def stitch_create(body: StitchBody, request: Request):
    import re

    from services.video_types import VIDEO_TYPES

    if not body.items:
        raise HTTPException(400, "upload at least one image or video clip")
    if len(body.items) > 30:
        raise HTTPException(400, "max 30 media items per video")
    if body.channel_key:
        ch_lookup = await db.channels.find_one({"key": body.channel_key})
        if not ch_lookup:
            raise HTTPException(400, f"unknown channel_key: {body.channel_key}")
        cfg = {
            "name": ch_lookup.get("name") or body.channel_key,
            "audience": ch_lookup.get("target_audience") or "General",
            "language": ch_lookup.get("language") or "hi",
            "tone": ch_lookup.get("tone") or "",
            "voice": ch_lookup.get("voice") or "local:auto",
            "music_mood": ch_lookup.get("music_mood") or "devotional",
            "music_volume": ch_lookup.get("music_volume", 0.16),
            "safety_level": ch_lookup.get("safety_level") or "general",
            "is_kids": bool(ch_lookup.get("is_kids")),
            "style_prefix": ch_lookup.get("style_prefix") or "",
            "cta_text": ch_lookup.get("cta_text") or "",
        }
    else:
        cfg = VIDEO_TYPES.get(body.video_type)
        if not cfg:
            raise HTTPException(400, "unknown video_type")

    chunks, total = [], 0
    for it in body.items:
        if not re.fullmatch(r"[0-9a-f]{16}", it.media_id):
            raise HTTPException(400, "invalid media_id")
        srcs = sorted((MEDIA_ROOT / "stitch").glob(f"{it.media_id}.*"))
        if not srcs:
            raise HTTPException(404, f"upload not found: {it.media_id} — re-upload the file")
        src = srcs[0]
        total += src.stat().st_size
        kind = "video" if src.suffix.lower() in STITCH_VIDEO_EXTS else "image"
        dur = None
        if kind == "image":
            dur = max(1.0, min(20.0, float(it.duration or 4.0)))
        elif it.duration:
            dur = max(1.0, min(60.0, float(it.duration)))
        chunks.append({"voiceover": (it.narration or "").strip()[:2000],
                       "media_path": str(src), "media_kind": kind, "duration": dur,
                       "beat": "story", "camera": "zoom_in"})
    if total > STITCH_MAX_TOTAL:
        raise HTTPException(400, "total media too large (max 250MB per video)")

    key = f"vt-{body.video_type}"
    ch = await db.channels.find_one({"key": key})
    if not ch:
        ch_doc = Channel(key=key, name=cfg["name"],
                         description=f"{cfg['name']} ({cfg['audience']}) — voice & music auto-selected",
                         language=cfg["language"], tone=cfg["tone"], voice=cfg["voice"],
                         music_mood=cfg["music_mood"], music_volume=cfg["music_volume"],
                         safety_level=cfg["safety_level"], is_kids=cfg["is_kids"],
                         style_prefix=cfg["style_prefix"], cta_text=cfg["cta_text"],
                         mode="slide", video_type=body.video_type)
        await db.channels.insert_one(ch_doc.to_mongo())
        ch = await db.channels.find_one({"key": key})

    story = Story(book_id=f"stitch-{utcnow().strftime('%Y%m%d-%H%M%S')}", channel_id=ch["_id"],
                  owner_id=await optional_user_id(request),
                  title_hindi=body.title.strip(),
                  title_english=body.title.strip()[:100] or "My stitched video",
                  source="Uploaded images & clips", category=cfg["name"], mode="stitch",
                  target_audience=cfg["audience"], visual_style=cfg["style_prefix"][:120],
                  script={"chunks": chunks, "music": body.music, "endcard": body.endcard,
                          "beat_sync": body.beat_sync},
                  status="script_ready", stage="Queued for stitching")
    res = await _reserve({"_id": story.id, "owner_id": story.owner_id})
    await db.stories.insert_one(story.to_mongo())
    job_id = await _enqueue_produce(story.id, f"Stitch: {(body.title or 'my media')[:40]}", res)
    return {"story_id": story.id, "job_id": job_id, "tokens_reserved": (res or {}).get("amount", 0)}


# ---------- voice preview ----------
PREVIEW_LINES = {"hi": "नमस्कार! यह आवाज़ आपकी हर कहानी को जीवंत कर देगी।",
                 "bn": "নমস্কার! এই কণ্ঠই আপনার গল্পকে প্রাণ দেবে।",
                 "en": "Hi! This is exactly how your stories will sound.",
                 "ta": "வணக்கம்! இந்தக் குரல் உங்கள் ஒவ்வொரு கதைக்கும் உயிர் கொடுக்கும்.",
                 "te": "నమస్కారం! ఈ గొంతు మీ ప్రతి కథకు ప్రాణం పోస్తుంది.",
                 "mr": "नमस्कार! हा आवाज तुमच्या प्रत्येक गोष्टीला जिवंत करेल.",
                 "gu": "નમસ્તે! આ અવાજ તમારી દરેક વાર્તાને જીવંત બનાવશે.",
                 "kn": "ನಮಸ್ಕಾರ! ಈ ಧ್ವನಿ ನಿಮ್ಮ ಪ್ರತಿಯೊಂದು ಕಥೆಗೆ ಜೀವ ತುಂಬುತ್ತದೆ.",
                 "ml": "നമസ്കാരം! ഈ ശബ്ദം നിങ്ങളുടെ ഓരോ കഥയ്ക്കും ജീവൻ നൽകും.",
                 "ur": "السلام علیکم! یہ آواز آپ کی ہر کہانی میں جان ڈال دے گی۔"}


class VoicePreviewBody(BaseModel):
    voice: str = "local:auto"
    language: str = "hi"
    tone: str = ""


@router.post("/tts/preview")
async def tts_preview(body: VoicePreviewBody, request: Request):
    """Short expressive sample of a voice so it can be auditioned before rendering (cached)."""
    import hashlib

    from services import media

    if (body.voice or "").startswith("clone:"):
        user = await _current_user(request)
        if not await db.voices.find_one({"_id": body.voice[6:], **({} if user.get("is_admin") else
                                                                  {"owner_id": user.get("user_id") or "-"})}):
            raise HTTPException(404, "voice not found")

    lang = (body.language or "hi").split("-")[0]
    text = PREVIEW_LINES.get(lang, PREVIEW_LINES["en"])
    # Do not reuse samples produced by the old implicit Gemini-expressive path.
    key = hashlib.sha1(f"local-tts-v1|{body.voice}|{lang}|{body.tone}".encode()).hexdigest()[:12]
    out = MEDIA_ROOT / "tmp" / f"voice-preview-{key}.mp3"
    lock = _PREVIEW_LOCKS.setdefault(key, asyncio.Lock())
    if not out.exists() or out.stat().st_size == 0:
        async with lock:
            if not out.exists() or out.stat().st_size == 0:
                direction = (body.tone or "").strip() or "warm dramatic storyteller, medium pace"
                try:
                    await media.synthesize_voice(text, body.voice, 1.0, out, lang_hint=lang,
                                                 direction=direction, expressive=True)
                except HTTPException:
                    raise
                except Exception as e:
                    out.unlink(missing_ok=True)
                    raise HTTPException(502, f"voice preview failed: {str(e)[:160]}")
    return {"url": f"/api/media/tmp/{out.name}", "voice": body.voice, "language": lang}


_PREVIEW_LOCKS: dict = {}
