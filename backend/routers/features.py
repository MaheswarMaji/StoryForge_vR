"""Render settings, price quotes, voices (Edge catalogue + cloned voices), music library, language versions and
hook/thumbnail variants."""
import asyncio
import os
import re
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

from db import db
from job_queue import enqueue
from models import Story, utcnow
from routes import _current_user, _owned_story
from services import media, render_opts
from services.ocr import MEDIA_ROOT

router = APIRouter(prefix="/api")


async def _user(request: Request) -> dict:
    user = await _current_user(request)
    if not user.get("user_id"):
        raise HTTPException(401, "sign in first")
    return user


async def _check_voice(voice: str, user: dict):
    """A clone: voice must belong to the caller (admins may use any)."""
    if voice.startswith("clone:"):
        q = {"_id": voice[6:], "status": "ready"}
        if not user.get("is_admin"):
            q["owner_id"] = user.get("user_id") or "-"
        if not await db.voices.find_one(q):
            raise HTTPException(400, "that cloned voice is not yours or no longer exists")


def _link(src: Path, dst: Path):
    """Hard-link (no extra disk) or copy a cached asset into another story."""
    if not src.exists() or dst.exists():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


# ---------- options / quote / render settings ----------
@router.get("/render/options")
async def render_options():
    from pricing import price_list
    from services import catalog, cloud_video, motion, music, router as prov, stock, studio_video

    return {"choices": {k: v for k, v in render_opts.CHOICES.items() if v}, "defaults": render_opts.DEFAULTS,
            "languages": render_opts.LANG_NAMES, "edge_voices": prov.EDGE_VOICES if prov.edge_enabled() else {},
            "kokoro_voices": sorted(prov.KOKORO_ALL), "clone_languages": sorted(prov.XTTS_LANGS),
            "music_moods": list(media.MOODS), "music_tracks": music.list_tracks(),
            "parallax": motion.available()[0], "stock": stock.configured(), "prices": price_list(),
            "cloud_models": [{"id": k, "label": v["label"], "note": v["note"], "usd_per_s": v["usd_per_s"]}
                             for k, v in cloud_video.MODELS.items()],
            "cloud_platform": cloud_video.platform_enabled() and bool(cloud_video.platform_key()),
            "modes": list(catalog.MODES), "clip_engines": list(catalog.CLIP_ENGINES),
            "clip_gpu_minutes": studio_video.gpu_minutes_per_clip(), "clip_model": studio_video.clip_model()}


@router.get("/stories/{story_id}/quote")
async def story_quote(story_id: str, request: Request):
    import credits

    s = await _owned_story(request, story_id)
    q = await credits.quote_for(s)
    q["balance"] = await credits.get_balance(s["owner_id"]) if s.get("owner_id") else None
    return q


class RenderBody(BaseModel):
    render: dict


@router.put("/stories/{story_id}/render")
async def set_story_render(story_id: str, body: RenderBody, request: Request):
    s = await _owned_story(request, story_id)
    if s.get("status") == "rendering":
        raise HTTPException(409, "pipeline busy — wait for the render to finish")
    patch = render_opts.sanitize(body.render)
    if "voice" in patch:
        await _check_voice(patch["voice"], await _current_user(request))
    merged = {**render_opts.sanitize(s.get("render") or {}), **patch}
    await db.stories.update_one({"_id": story_id}, {"$set": {"render": merged, "updated_at": utcnow()}})
    return {"render": merged, "effective": render_opts.resolve({**s, "render": merged})}


@router.get("/me/render-preset")
async def get_preset(request: Request):
    user = await _user(request)
    return {"preset": render_opts.sanitize(user.get("render_preset") or {}), "defaults": render_opts.DEFAULTS}


@router.put("/me/render-preset")
async def put_preset(body: RenderBody, request: Request):
    user = await _user(request)
    preset = render_opts.sanitize(body.render)
    if "voice" in preset:
        await _check_voice(preset["voice"], user)
    await db.users.update_one({"user_id": user["user_id"]}, {"$set": {"render_preset": preset}})
    return {"preset": preset}


# ---------- cloned voices ----------
def _voice_dir() -> Path:
    from services.storage import STORAGE_ROOT
    d = STORAGE_ROOT / "voices"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _voice_out(v: dict) -> dict:
    return {"id": v["_id"], "name": v.get("name", ""), "voice": f"clone:{v['_id']}", "status": v.get("status"),
            "seconds": v.get("seconds"), "created_at": v.get("created_at")}


@router.get("/voices")
async def list_voices(request: Request):
    user = await _user(request)
    return [_voice_out(v) async for v in db.voices.find({"owner_id": user["user_id"]}).sort("created_at", -1)]


@router.post("/voices")
async def create_voice(request: Request, name: str = Form(...), consent: bool = Form(False),
                       file: UploadFile = File(...)):
    """Clone a voice from a 10-30 s sample. The uploader must confirm it is their own voice (or they have permission)."""
    user = await _user(request)
    if not consent:
        raise HTTPException(400, "confirm that this is your own voice or that you have the speaker's permission")
    if await db.voices.count_documents({"owner_id": user["user_id"]}) >= 5:
        raise HTTPException(400, "at most 5 cloned voices per account — delete one first")
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(400, "sample too large (max 20 MB)")
    vid = uuid.uuid4().hex
    raw = MEDIA_ROOT / "tmp" / f"voice-upload-{vid}{Path(file.filename or 'a.wav').suffix[:6]}"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(data)
    out = _voice_dir() / f"{vid}.wav"
    try:  # trim leading/trailing silence, mono 22.05 kHz, loudness-normalised, max 30 s
        await media.run_ffmpeg(
            "ffmpeg", "-y", "-i", str(raw), "-af",
            "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
            "silenceremove=start_periods=1:start_threshold=-45dB,areverse,loudnorm=I=-20",
            "-t", "30", "-ar", "22050", "-ac", "1", str(out))
    except RuntimeError:
        raise HTTPException(400, "could not read that audio file")
    finally:
        raw.unlink(missing_ok=True)
    secs = media.ffprobe_duration(out)
    if secs < 6:
        out.unlink(missing_ok=True)
        raise HTTPException(400, f"sample has only {secs:.1f}s of speech — record 10-30 seconds of clear speech")
    doc = {"_id": vid, "owner_id": user["user_id"], "name": name.strip()[:60] or "My voice", "path": str(out),
           "seconds": round(secs, 1), "status": "ready", "created_at": utcnow(),
           "consent": {"at": utcnow(), "by": user.get("email", ""),
                       "text": "Uploader confirmed this is their own voice or that they have the speaker's permission."}}
    await db.voices.insert_one(doc)
    return _voice_out(doc)


@router.delete("/voices/{voice_id}")
async def delete_voice(voice_id: str, request: Request):
    user = await _user(request)
    v = await db.voices.find_one({"_id": voice_id, "owner_id": user["user_id"]})
    if not v:
        raise HTTPException(404, "voice not found")
    Path(v.get("path", "")).unlink(missing_ok=True)
    await db.voices.delete_one({"_id": voice_id})
    return {"ok": True}


# ---------- music library ----------
@router.get("/music")
async def list_music():
    from services import music
    return music.list_tracks()


@router.post("/admin/music")
async def upload_music(request: Request, mood: str = Form(...), title: str = Form(""), license: str = Form(...),
                       source: str = Form(""), attribution: str = Form(""), file: UploadFile = File(...)):
    import json
    from services import music

    if not (await _current_user(request)).get("is_admin"):
        raise HTTPException(403, "admin only")
    if mood not in media.MOODS:
        raise HTTPException(400, f"mood must be one of {', '.join(media.MOODS)}")
    if not license.strip():
        raise HTTPException(400, "record the track's licence (e.g. 'Pixabay Content License', 'CC0', 'YouTube Audio Library')")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in music.AUDIO_EXT:
        raise HTTPException(400, "upload an mp3 / wav / m4a / ogg file")
    data = await file.read()
    if len(data) > 30 * 1024 * 1024:
        raise HTTPException(400, "track too large (max 30 MB)")
    name = re.sub(r"[^a-z0-9]+", "-", (title or Path(file.filename).stem).lower()).strip("-")[:50] or uuid.uuid4().hex[:8]
    dest = music.LIBRARY / mood / f"{name}{ext}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    meta = {"title": title.strip() or Path(file.filename).stem, "license": license.strip()[:200],
            "source": source.strip()[:300], "duration": round(media.ffprobe_duration(dest), 1),
            "attribution": attribution.strip()[:400],
            "uploaded_at": utcnow().isoformat()}
    music._meta_path(dest).write_text(json.dumps(meta, ensure_ascii=False))
    return next(t for t in music.list_tracks(mood) if t["file"] == dest.name)


@router.delete("/admin/music")
async def delete_music(track: str, request: Request):
    from services import music

    if not (await _current_user(request)).get("is_admin"):
        raise HTTPException(403, "admin only")
    p = music._resolve_lib(track)
    if not p:
        raise HTTPException(404, "track not found")
    p.unlink(missing_ok=True)
    music._meta_path(p).unlink(missing_ok=True)
    return {"ok": True}


# ---------- language versions ----------
class LanguageBody(BaseModel):
    language: str
    voice: str = ""


@router.post("/stories/{story_id}/language-version")
async def create_language_version(story_id: str, body: LanguageBody, request: Request):
    """New story in another language that reuses this story's frames, stock picks and animated clips."""
    from services import router as prov

    src = await _owned_story(request, story_id)
    if src.get("source_story_id"):
        raise HTTPException(400, "make language versions from the original story")
    if not (src.get("script") or {}).get("chunks"):
        raise HTTPException(409, "the story has no script yet")
    if (src.get("mode") or "slide") == "stitch":
        raise HTTPException(400, "stitched videos have no script to translate")
    lang = body.language
    if lang not in render_opts.LANG_NAMES:
        raise HTTPException(400, "unsupported language")
    channel = await db.channels.find_one({"_id": src["channel_id"]}) or {}
    if lang == render_opts.resolve(src, channel)["lang"]:
        raise HTTPException(400, "that is already the story's language")
    existing = await db.stories.find_one({"source_story_id": story_id, "render.language": lang})
    if existing:
        raise HTTPException(409, f"a {render_opts.LANG_NAMES[lang]} version already exists")
    voice = body.voice.strip() or (f"edge:{(prov.EDGE_VOICES.get(lang) or prov.EDGE_VOICES['en'])[0]}"
                                   if prov.edge_enabled() else "")
    await _check_voice(voice, await _current_user(request))

    keep = ("book_id", "channel_id", "owner_id", "source", "category", "characters", "setting", "conflict", "twist",
            "climax", "resolution", "moral", "emotional_tone", "target_audience", "visual_style", "estimated_length",
            "mode", "clip_coverage", "clip_engine", "target_seconds", "source_url", "policy")
    story = Story(**{k: src[k] for k in keep if k in src},
                  title_hindi=src.get("title_hindi", ""), title_english=src.get("title_english", ""),
                  character_sheet={**(src.get("character_sheet") or {}), "visuals_stale": False},
                  render=render_opts.sanitize({**(src.get("render") or {}), "language": lang, "voice": voice}),
                  source_story_id=story_id, status="scripting",
                  stage=f"Queued: translating narration to {render_opts.LANG_NAMES[lang]}")
    new_id = story.id

    def _copy_assets():
        n = len(src["script"]["chunks"])
        for i in range(n):
            _link(MEDIA_ROOT / "frames" / story_id / f"{i:02d}.png", MEDIA_ROOT / "frames" / new_id / f"{i:02d}.png")
        _link(MEDIA_ROOT / "char" / f"{story_id}.png", MEDIA_ROOT / "char" / f"{new_id}.png")
        reused = []
        for k, r in (((src.get("media") or {}).get("clip_report")) or {}).items():
            raw = MEDIA_ROOT / "tmp" / f"{story_id}-raw-{int(r['index']):02d}.mp4"
            if r.get("status") == "animated" and raw.exists():
                _link(raw, MEDIA_ROOT / "tmp" / f"{new_id}-raw-{int(r['index']):02d}.mp4")
                reused.append(int(r["index"]))
        return sorted(reused)

    reused = await asyncio.to_thread(_copy_assets)
    doc = story.to_mongo()
    doc["media"] = {"reuse_raw": reused, "stock": (src.get("media") or {}).get("stock") or {}}
    await db.stories.insert_one(doc)
    job_id = await enqueue("translate", new_id, f"Translate → {render_opts.LANG_NAMES[lang]}: "
                                                f"{(src.get('title_english') or story_id)[:40]}")
    return {"story_id": new_id, "job_id": job_id, "reused_clips": len(reused)}


@router.get("/stories/{story_id}/versions")
async def language_versions(story_id: str, request: Request):
    s = await _owned_story(request, story_id)
    root = s.get("source_story_id") or story_id
    out = []
    async for v in db.stories.find({"$or": [{"_id": root}, {"source_story_id": root}]},
                                   {"title_english": 1, "status": 1, "render": 1, "source_story_id": 1, "channel_id": 1}):
        out.append({"id": v["_id"], "title": v.get("title_english", ""), "status": v.get("status"),
                    "language": (v.get("render") or {}).get("language") or "", "original": not v.get("source_story_id")})
    return out


# ---------- hook / thumbnail variants ----------
@router.post("/stories/{story_id}/variants")
async def make_variants(story_id: str, request: Request):
    s = await _owned_story(request, story_id)
    if not (s.get("script") or {}).get("chunks"):
        raise HTTPException(409, "the story has no script yet")
    await db.stories.update_one({"_id": story_id}, {"$set": {"variants": {"status": "running"}}})
    job_id = await enqueue("variants", story_id, f"Variants: {(s.get('title_english') or story_id)[:40]}")
    return {"job_id": job_id}


class ApplyVariantBody(BaseModel):
    hook: int = -1
    thumbnail: int = -1


@router.post("/stories/{story_id}/variants/apply")
async def apply_variant(story_id: str, body: ApplyVariantBody, request: Request):
    s = await _owned_story(request, story_id)
    if s.get("status") == "rendering":
        raise HTTPException(409, "pipeline busy — wait for the render to finish")
    v = s.get("variants") or {}
    out = {}
    if body.hook >= 0:
        hooks = v.get("hooks") or []
        if body.hook >= len(hooks):
            raise HTTPException(400, "no such hook")
        chunks = s["script"]["chunks"]
        chunks[0]["voiceover"] = hooks[body.hook]["text"]
        for p in (MEDIA_ROOT / "audio" / story_id / "00.mp3", MEDIA_ROOT / "clips" / story_id / "00.mp4"):
            p.unlink(missing_ok=True)  # the scene image stays; only narration + clip re-render
        await db.stories.update_one({"_id": story_id}, {"$set": {
            "script.chunks": chunks, "variants.applied_hook": body.hook, "status": "edits_requested",
            "stage": "New hook applied — re-render to hear it (only scene 1 re-renders)", "updated_at": utcnow()}})
        out["hook"] = hooks[body.hook]["text"]
    if body.thumbnail >= 0:
        thumbs = v.get("thumbnails") or []
        if body.thumbnail >= len(thumbs):
            raise HTTPException(400, "no such thumbnail text")
        text = thumbs[body.thumbnail]
        art = MEDIA_ROOT / "frames" / story_id / "00.png"
        if art.exists():
            channel = await db.channels.find_one({"_id": s["channel_id"]}) or {}
            media.set_canvas(render_opts.resolve(s, channel)["aspect"])
            await asyncio.to_thread(media.overlay_title_on_image, art, text, channel.get("name", ""),
                                    MEDIA_ROOT / "thumbs" / f"{story_id}.jpg")
        await db.stories.update_one({"_id": story_id}, {"$set": {
            "metadata.thumbnail_text": text, "variants.applied_thumbnail": body.thumbnail, "updated_at": utcnow(),
            # new query string so browsers fetch the redrawn image
            "media.thumbnail": f"/api/media/thumbs/{story_id}.jpg?v={int(utcnow().timestamp())}"}})
        out["thumbnail"] = text
    return out


# ---------- system health (backend/health.py, timer storyforge-health) ----------
@router.get("/admin/health")
async def system_health(request: Request):
    if not (await _current_user(request)).get("is_admin"):
        raise HTTPException(403, "admin only")
    snap = await db.settings.find_one({"key": "health"}, {"_id": 0, "alert_state": 0, "key": 0}) or {}
    return snap


@router.get("/templates")
async def list_templates():
    from services import templates
    return {"templates": templates.TEMPLATES}


# ---------- scene sound effects library ----------
@router.get("/sfx")
async def list_sfx(request: Request):
    from services import sfx
    await _user(request)
    import json

    def info(f):
        try:
            m = json.loads(Path(f"{f}.json").read_text())
        except (OSError, ValueError):
            m = {}
        return {"name": f.name, "url": f"/api/media/sfx_library/{f.parent.name}/{f.name}", "title": m.get("title") or f.stem,
                "license": m.get("license", ""), "attribution": m.get("attribution", ""), "source": m.get("source", ""),
                "clap": m.get("clap")}
    return {"tags": [{"tag": t, "files": [info(f) for f in sfx.library_files(t)]} for t in sfx.TAGS]}


@router.delete("/admin/sfx")
async def delete_sfx(request: Request, tag: str, name: str):
    from services import sfx
    if not (await _current_user(request)).get("is_admin"):
        raise HTTPException(403, "admin only")
    f = sfx.LIBRARY / tag / Path(name).name
    if tag not in sfx.TAGS or not f.exists():
        raise HTTPException(404, "sound not found")
    f.unlink()
    Path(f"{f}.json").unlink(missing_ok=True)
    return {"ok": True}


@router.post("/admin/sfx")
async def upload_sfx(request: Request, tag: str = Form(...), license: str = Form(...), file: UploadFile = File(...)):
    """Add a recorded sound for a tag (replaces the synthesised fallback for that tag). Record the licence."""
    import json
    from services import music, sfx

    if not (await _current_user(request)).get("is_admin"):
        raise HTTPException(403, "admin only")
    if tag not in sfx.TAGS:
        raise HTTPException(400, f"tag must be one of {', '.join(sfx.TAGS)}")
    if not license.strip():
        raise HTTPException(400, "record the sound's licence (e.g. 'CC0', 'Pixabay Content License')")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in music.AUDIO_EXT:
        raise HTTPException(400, "upload an mp3 / wav / m4a / ogg file")
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(400, "sound too large (max 15 MB)")
    name = re.sub(r"[^a-z0-9]+", "-", Path(file.filename).stem.lower()).strip("-")[:50] or uuid.uuid4().hex[:8]
    dest = sfx.LIBRARY / tag / f"{name}{ext}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    dest.with_suffix(dest.suffix + ".json").write_text(json.dumps({"license": license.strip()[:200], "uploaded_at": utcnow().isoformat()}))
    return {"tag": tag, "file": dest.name}


@router.get("/director/options")
async def director_options():
    """Vocabularies for the per-scene director panel."""
    from pipeline import EDIT_OPS
    from services import sfx, shots
    return {"shots": {k: v for k, v in shots.SHOTS.items()},
            "cameras": {k: v[0] for k, v in shots.CAMERAS.items()},
            "sfx": list(sfx.TAGS), "edit_ops": list(EDIT_OPS)}
