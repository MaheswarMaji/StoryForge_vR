"""Gemini help for the automatic repair (owner 2026-11-21: "use gemini normal flash models, not omni").

Flow, used by pipeline._try_gemini_repairs before the local repair runs:
  1. the finished video goes to the story owner's Google Drive (link recorded and quoted in the prompt; best effort —
     a missing Drive connection never stops the repair) and to Gemini's Files API (what Gemini actually watches);
  2. ONE Gemini Flash text call reviews only the flagged segments (video offsets) plus each scene's current still, with
     the QC findings, cast and scene text, and returns per scene: what is wrong, a fix instruction, a corrected
     one-moment still description and (for motion faults) a corrected motion description;
  3. per visual scene, a Gemini Flash IMAGE model may edit the still directly (only when a key has image quota — the
     free tier has none, measured 2026-11-21); otherwise the corrected description drives the existing local redraw.
The local studio always animates and assembles; Gemini never returns finished clips (omni video has 0 free quota).

Quota balance with the scripts (they used every Flash model of every key to 20/20 on 2026-11-19/20): every repair
request is counted in the SAME per key/model ledger the director uses (db.settings "gemini_requests"), and
script_cap() holds back GEMINI_REPAIR_RESERVE requests per key on the repair's first model, returned to the scripts in
the last hours of Google's quota day. GEMINI_REPAIR_DAILY_CALLS caps the repair's own use per day."""
import asyncio
import base64
import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path

import httpx

from db import db
from services import gemini

REVIEW_MODELS = gemini.TEXT_MODELS
IMAGE_MODELS = gemini.IMAGE_MODELS
# all failing scenes of a video in ONE review call (owner 2026-11-21: "all repairs through the new channel")
MAX_SCENES = int(os.environ.get("GEMINI_REPAIR_MAX_SCENES", "16"))
LEDGER = {"key": "gemini_requests"}


@dataclass(frozen=True)
class Config:
    owner_id: str
    daily_calls: int
    repair_id: str = ""


def enabled() -> bool:
    return os.environ.get("GEMINI_REPAIR_ENABLED") == "1"


def config_for(story: dict) -> Config | None:
    cap = int(os.environ.get("GEMINI_REPAIR_DAILY_CALLS", "6"))
    if not enabled() or cap < 1 or not _keys():
        return None
    return Config(str(story.get("owner_id") or ""), cap, str((story.get("media") or {}).get("paid_repair_id") or ""))


def _keys() -> list:
    return [k for k in gemini.gemini_keys() if k != os.getenv("GEMINI_API_KEY_Paid", "").strip() and gemini._SPENT.get(k) != "forever"]


def _kid(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:8]   # same id as director._key_id


def _field(kid: str, model: str) -> str:
    return f"{kid}:{model.replace('.', '_')}"


def _per_model_day() -> int:
    return int(os.environ.get("GEMINI_PER_MODEL_DAY", "20"))


# ── balance with the scripts ────────────────────────────────────────────────────────────────────────────────────────
def script_cap(used: dict, kid: str, model: str) -> int:
    """How many requests the SCRIPTS may make today on this key/model: the free daily limit minus what is still held
    for repair (GEMINI_REPAIR_RESERVE on the repair's first model, less what repair already used there). The hold is
    released from GEMINI_REPAIR_RELEASE_HOUR of Google's quota day (default 21 → the last 3 h before it resets)."""
    cap = _per_model_day()
    if not enabled() or not REVIEW_MODELS or model != REVIEW_MODELS[0]:
        return cap
    hour = (datetime.utcnow() - timedelta(hours=8)).hour
    if hour >= int(os.environ.get("GEMINI_REPAIR_RELEASE_HOUR", "21")):
        return cap
    hold = int(os.environ.get("GEMINI_REPAIR_RESERVE", "2"))
    # Audit and targeted repair share the reserve.
    field = _field(kid, model)
    consumed = int(used.get("repair:" + field, 0)) + int(used.get("audit:" + field, 0))
    return cap - max(0, hold - consumed)


async def _reserve(cfg: Config, kid: str, model: str) -> bool:
    """Atomically count one repair request on this key/model — only while the model is under Google's daily limit and
    the repair under its own daily cap. Counted BEFORE sending (a timed-out request is still counted by Google)."""
    day = gemini._quota_day()
    shared, own, total = (f"days.{day}.{_field(kid, model)}", f"days.{day}.repair:{_field(kid, model)}",
                          f"days.{day}.repair_total")
    await db.settings.update_one(LEDGER, {"$setOnInsert": LEDGER}, upsert=True)
    res = await db.settings.update_one(
        {**LEDGER, shared: {"$not": {"$gte": _per_model_day()}}, total: {"$not": {"$gte": cfg.daily_calls}}},
        {"$inc": {shared: 1, own: 1, total: 1}})
    return bool(res.modified_count)


async def _refused(kid: str, model: str, daily: bool):
    """Google refused before doing any work: the repair gets its count back; a daily refusal marks the model used up
    for today for everyone (as the director does), so no further request is sent to it."""
    day = gemini._quota_day()
    upd = {"$inc": {f"days.{day}.repair:{_field(kid, model)}": -1, f"days.{day}.repair_total": -1}}
    if daily:
        upd["$max"] = {f"days.{day}.{_field(kid, model)}": _per_model_day()}
    else:
        upd["$inc"][f"days.{day}.{_field(kid, model)}"] = -1
    await db.settings.update_one(LEDGER, upd)


def _daily_429(r: httpx.Response) -> bool:
    return r.status_code == 429 and any(k in r.text for k in ("PerDay", "per day", "perDay"))


async def budget_left(cfg: Config) -> bool:
    day = gemini._quota_day()
    doc = await db.settings.find_one(LEDGER) or {}
    used = (doc.get("days") or {}).get(day) or {}
    if int(used.get("repair_total", 0)) >= cfg.daily_calls:
        return False
    return any(int(used.get(_field(_kid(k), m), 0)) < _per_model_day() for k in _keys() for m in REVIEW_MODELS)


# ── Drive ──────────────────────────────────────────────────────────────────────────────────────────────────────────
async def drive_link(cfg: Config, video: Path, mime_type: str = "video/mp4") -> str:
    """Upload (once per file content) to the story owner's Drive; '' when Drive is not connected or fails."""
    if not cfg.owner_id:
        return ""
    try:
        return await _drive_upload(cfg.owner_id, video, mime_type)
    except Exception as e:
        print(f"[gemini repair] Drive upload skipped ({type(e).__name__}: {str(e)[:160]})", flush=True)
        return ""


async def _drive_upload(owner_id: str, video: Path, mime_type: str = "video/mp4") -> str:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    from services.social import drive_credentials
    from services.social_accounts import drive_config

    account = await drive_config(owner_id)
    if not account.get("refresh_token"):
        raise RuntimeError("Google Drive is not connected (Settings → Google Drive for Gemini Repair)")
    creds = drive_credentials(account["refresh_token"], account["app"])

    def digest():
        h = hashlib.sha256()
        with video.open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest()

    sha = await asyncio.to_thread(digest)
    folder = os.environ.get("GEMINI_REPAIR_DRIVE_FOLDER_ID", "").strip()

    def upload():
        service = build("drive", "v3", credentials=creds, cache_discovery=False)
        q = f"appProperties has {{ key='storyforge_sha256' and value='{sha}' }} and trashed=false"
        if folder:
            q += f" and '{folder}' in parents"
        rows = service.files().list(q=q, fields="files(id,webViewLink)", pageSize=1).execute().get("files", [])
        if rows:
            return rows[0].get("webViewLink") or f"https://drive.google.com/file/d/{rows[0]['id']}/view"
        body = {"name": video.name, "mimeType": mime_type, "appProperties": {"storyforge_sha256": sha}}
        if folder:
            body["parents"] = [folder]
        row = service.files().create(body=body, fields="id,webViewLink",
                                     media_body=MediaFileUpload(str(video), mimetype=mime_type, resumable=True)).execute()
        return row.get("webViewLink") or f"https://drive.google.com/file/d/{row['id']}/view"

    return await asyncio.to_thread(upload)


async def drive_delete(cfg: Config, link: str) -> bool:
    """Delete the uploaded video from the owner's Drive once Gemini has used it (owner 2026-11-21: "ensure deleting
    from drive post processing"). drive.file scope: only files StoryForge itself uploaded can be deleted."""
    import re
    m = re.search(r"/d/([\w-]+)", link or "")
    if not m or not cfg.owner_id:
        return False
    try:
        from googleapiclient.discovery import build
        from services.social import drive_credentials
        from services.social_accounts import drive_config
        account = await drive_config(cfg.owner_id)
        creds = drive_credentials(account["refresh_token"], account["app"])
        await asyncio.to_thread(lambda: build("drive", "v3", credentials=creds, cache_discovery=False)
                                .files().delete(fileId=m[1]).execute())
        print(f"[gemini repair] Drive copy deleted ({m[1]})", flush=True)
        return True
    except Exception as e:
        print(f"[gemini repair] Drive copy NOT deleted ({type(e).__name__}: {str(e)[:160]})", flush=True)
        return False


# ── Gemini Files API ───────────────────────────────────────────────────────────────────────────────────────────────
async def _upload_video(client: httpx.AsyncClient, key: str, video: Path) -> tuple[str, str]:
    """(file uri, file name) of the video in this KEY's project (a file is only visible to the project that made it)."""
    size = video.stat().st_size
    started = await client.post(f"{gemini.BASE.replace('/v1beta', '/upload/v1beta')}/files", headers={
        "x-goog-api-key": key, "X-Goog-Upload-Protocol": "resumable", "X-Goog-Upload-Command": "start",
        "X-Goog-Upload-Header-Content-Length": str(size), "X-Goog-Upload-Header-Content-Type": "video/mp4"},
        json={"file": {"display_name": video.name}})
    started.raise_for_status()
    url = started.headers.get("x-goog-upload-url")
    if not url:
        raise RuntimeError("Gemini did not return a video upload URL")
    done = await client.post(url, content=await asyncio.to_thread(video.read_bytes), headers={
        "X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"})
    done.raise_for_status()
    f = done.json().get("file") or {}
    name = f.get("name")
    if not name:
        raise RuntimeError("Gemini did not return the uploaded video")
    uri = f.get("uri") or f"{gemini.BASE}/{name}"
    async with asyncio.timeout(300):
        while True:
            st = await client.get(f"{gemini.BASE}/{name}", headers={"x-goog-api-key": key})
            st.raise_for_status()
            state = st.json().get("state")
            if state == "ACTIVE":
                return uri, name
            if state not in ("PROCESSING", None):
                raise RuntimeError(f"Gemini video processing {state}")
            await asyncio.sleep(3)


async def _delete_file(client: httpx.AsyncClient, key: str, name: str):
    try:
        await client.delete(f"{gemini.BASE}/{name}", headers={"x-goog-api-key": key})
    except Exception:
        pass


def jpeg(source: Path, edge: int = 1280) -> bytes:
    from PIL import Image
    with Image.open(source) as im:
        im = im.convert("RGB")
        im.thumbnail((edge, edge))
        out = BytesIO()
        im.save(out, "JPEG", quality=90)
    return out.getvalue()


# ── review ─────────────────────────────────────────────────────────────────────────────────────────────────────────
REVIEW_PROMPT = """You are the repair supervisor of an animated mythology video (story: {title}; art direction: {style}).
{source}
Our automatic checks flagged these scenes (JSON below: timestamps, fault kind, the checks' findings, the cast with their
looks, framing, the current still description, motion description and narration).

For EACH scene: watch its segment and look at its still, confirm what is visibly wrong (extra or duplicated people,
wrong face/age/costume, count arms and hands for each person, verify four-armed Vishnu holds one chakra, conch, mace and lotus, deformed hands or faces, text in the picture, a picture that does not match
the narration, broken or jarring motion), then write:
- "problem": what is wrong, concretely (max 40 words);
- "instruction": a precise edit instruction for the still that fixes ONLY that (max 60 words);
- "visual": a corrected still description — ONE frozen moment, start with the framing ("Close-up of …", "Medium shot of
  …", "Wide shot of …"), name EVERY cast member listed for the scene and NO other character, no unnamed onlookers unless
  the moment needs a distant crowd (then set "crowd": true), no montage/panels/sequence, present tense, English, max 45
  words, keep the setting, light and mood;
- "motion": for a "motion" fault, a corrected camera/character motion description for a few seconds of animation
  (max 40 words, same cast only); otherwise "".
Keep the script, characters, art direction and continuity. Omit a scene only if nothing is visibly wrong.
Return JSON only: {{"scenes": [{{"scene": <number>, "problem": "...", "instruction": "...", "visual": "...", "crowd": false, "motion": ""}}]}}

SCENES:
{scenes}"""


def parse_review(raw: str, scenes: list[dict]) -> dict[int, dict]:
    """{scene index: note} for the requested scenes only, every text field trimmed and length-capped."""
    from services.llm import parse_json
    wanted = {s["scene"] for s in scenes}
    out = {}
    # Gemini sometimes answers with the bare list instead of {"scenes": [...]} (2026-11-21: AttributeError 'list'
    # object has no attribute 'get' lost a counted review) — both shapes are read, non-object rows skipped
    obj = parse_json(raw) or {}
    rows = obj if isinstance(obj, list) else (obj.get("scenes") if isinstance(obj, dict) else None) or []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        n = row.get("scene")
        if type(n) is not int or n not in wanted:
            continue
        note = {k: str(row.get(k) or "").strip()[:600] for k in ("problem", "instruction", "visual", "motion")}
        note["crowd"] = bool(row.get("crowd"))
        if note["instruction"] or note["visual"] or note["motion"]:
            out[n - 1] = note
    return out


async def review(cfg: Config, video: Path | None, scenes: list[dict], stills: dict, title: str, style: str,
                 link: str) -> tuple[dict[int, dict], str]:
    """One Gemini Flash call over the flagged segments → ({scene index: note}, model used). Raises when no key/model
    has quota left or Gemini fails — the caller keeps the local repair."""
    if video is not None:
        source = (f"The finished video is in the owner's Google Drive: {link or '(not uploaded)'}\nAttached are ONLY "
                  "the flagged segments of that video, each followed by the still image the segment was animated from.")
    else:  # the final cut is out of date / missing: the scenes' current stills alone (owner 2026-11-21)
        source = ("The finished video is out of date, so attached are the CURRENT still images of the flagged scenes "
                  "(each scene is animated from its still). Judge the stills; ignore the motion checks you cannot see.")
    prompt = REVIEW_PROMPT.format(title=title, style=style, source=source,
                                  scenes=json.dumps(scenes, ensure_ascii=False))
    last = "no Gemini key/model with repair quota left today"
    async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=30)) as client:
        for key in _keys():
            kid, uploaded = _kid(key), None
            try:
                for model in REVIEW_MODELS:
                    if not await _reserve(cfg, kid, model):
                        continue
                    if uploaded is None and video is not None:
                        try:
                            uploaded = await _upload_video(client, key, video)
                        except Exception as exc:
                            # this key's upload failed (key #1's project is suspended, 2026-11-21): count back, the
                            # NEXT key is tried — one bad key no longer ends the whole review
                            await _refused(kid, model, daily=False)
                            code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                            last = f"video upload: {type(exc).__name__} {code or str(exc)[:120]}".replace(key, "<key>")
                            print(f"[gemini repair] {last}", flush=True)
                            if code in (401, 403):
                                gemini.mark_key_spent(key, forever=True)
                            break
                    parts = []
                    for s in scenes:
                        if not uploaded or s.get("start_seconds") is None:
                            if stills.get(s["scene"]):
                                parts.append({"text": f"Scene {s['scene']} still:"})
                                parts.append({"inlineData": {"mimeType": "image/jpeg",
                                                             "data": base64.b64encode(stills[s["scene"]]).decode()}})
                            continue
                        a, b = max(0.0, s["start_seconds"] - 0.5), s["end_seconds"] + 0.5
                        parts.append({"text": f"Scene {s['scene']} segment ({a:.1f}–{b:.1f} s of the video):"})
                        parts.append({"fileData": {"mimeType": "video/mp4", "fileUri": uploaded[0]},
                                      "videoMetadata": {"startOffset": f"{a:.1f}s", "endOffset": f"{b:.1f}s"}})
                        if stills.get(s["scene"]):
                            parts.append({"text": f"Scene {s['scene']} still:"})
                            parts.append({"inlineData": {"mimeType": "image/jpeg",
                                                         "data": base64.b64encode(stills[s["scene"]]).decode()}})
                    parts.append({"text": prompt})
                    try:
                        r = await client.post(f"{gemini.BASE}/models/{model}:generateContent",
                                              headers={"x-goog-api-key": key},
                                              json={"contents": [{"role": "user", "parts": parts}],
                                                    "generationConfig": {"temperature": 0.2,
                                                                         "responseMimeType": "application/json"}})
                    except httpx.TimeoutException:
                        raise RuntimeError(f"{model}: read timeout (request counted)")
                    if r.status_code == 200:
                        cand = (r.json().get("candidates") or [{}])[0]
                        txt = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or []
                                      if not p.get("thought"))
                        if not txt.strip():
                            last = f"{model}: empty answer ({cand.get('finishReason', '?')})"
                            continue
                        return parse_review(txt, scenes), model
                    last = f"{model}: {r.status_code} {r.text[:160]}".replace(key, "<key>")
                    print(f"[gemini repair] review {last[:200]}", flush=True)
                    if r.status_code in (401, 403):
                        await _refused(kid, model, daily=False)
                        gemini.mark_key_spent(key, forever=True)
                        break
                    if r.status_code == 429 or r.status_code >= 500:
                        # refused or overloaded (503 "high demand", 2026-11-21): no work done — not charged
                        await _refused(kid, model, daily=_daily_429(r))
            finally:
                if uploaded:
                    await _delete_file(client, key, uploaded[1])
    raise RuntimeError(last)


# ── still edit (Flash image) ───────────────────────────────────────────────────────────────────────────────────────
def paid_edit(cfg, frame, instruction, refs):
    digest = hashlib.sha256(frame.read_bytes()).hexdigest()
    story, scene = frame.parent.name, int(frame.stem) + 1
    return {"story": story, "scene": scene, "base": str(frame), "instruction": instruction,
            "refs": [str(path) for path in refs], "repair_id": cfg.repair_id or story,
            "request_id": f"{story}/{scene}/{digest}"}


async def edit_stills(edits):
    """Collect one shared batch for the repair round and reuse batches after a retry."""
    from tools import paid_repair
    if not edits or not os.getenv("GEMINI_API_KEY_Paid"):
        return {}
    batches, pending, candidates = {}, [], {}
    for edit in edits:
        rid = edit["request_id"]
        name = paid_repair.existing_batch(rid)
        if name:
            batches.setdefault(name, set()).add(rid)
        else:
            pending.append(edit)
    async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=20)) as client:
        if pending:
            pending = pending[:paid_repair.available_images(pending[0]["repair_id"])]
        if pending:
            try:
                name = await paid_repair.submit(client, pending)
                batches[name] = {edit["request_id"] for edit in pending}
            except (paid_repair.OverBudget, httpx.HTTPError, RuntimeError) as exc:
                print(f"[gemini repair] paid batch submission failed ({type(exc).__name__})", flush=True)
        for name, request_ids in batches.items():
            try:
                paths = await paid_repair.collect(client, name, wait=900, request_ids=request_ids)
                candidates.update({int(path.name.split(".")[0]): path for path in paths})
            except (httpx.HTTPError, OSError, ValueError) as exc:
                print(f"[gemini repair] paid batch collection failed ({type(exc).__name__})", flush=True)
    return candidates


async def edit_still(cfg: Config, frame: Path, instruction: str, out: Path, refs=()) -> str:
    """Edit the scene's still with a Gemini Flash image model; writes `out` at the frame's own size and returns the
    model, or '' when no key has image quota (free tier: none) — the caller then redraws locally."""
    if os.getenv("GEMINI_PAID_STILL_REPAIR") == "1":
        from tools import paid_repair
        if not os.getenv("GEMINI_API_KEY_Paid"):
            return ""
        edit = paid_edit(cfg, frame, instruction, refs)
        async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=20)) as client:
            name = paid_repair.existing_batch(edit["request_id"]) or await paid_repair.submit(client, [edit])
            candidates = await paid_repair.collect(client, name, request_ids={edit["request_id"]})
        if candidates:
            out.write_bytes(candidates[0].read_bytes())
            return paid_repair.MODEL
        return ""
    from PIL import Image, ImageOps
    with Image.open(frame) as im:
        size = im.size
    src = base64.b64encode(jpeg(frame, 1536)).decode()
    async with httpx.AsyncClient(timeout=httpx.Timeout(240, connect=30)) as client:
        for key in _keys():
            kid = _kid(key)
            for model in IMAGE_MODELS:
                if not await _reserve(cfg, kid, model):
                    continue
                try:
                    r = await client.post(f"{gemini.BASE}/models/{model}:generateContent",
                                          headers={"x-goog-api-key": key},
                                          json={"contents": [{"role": "user", "parts": [
                                              {"inlineData": {"mimeType": "image/jpeg", "data": src}},
                                              {"text": instruction}]}],
                                              "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}})
                except httpx.TimeoutException:
                    continue
                if r.status_code == 200:
                    cand = (r.json().get("candidates") or [{}])[0]
                    for p in (cand.get("content") or {}).get("parts") or []:
                        data = (p.get("inlineData") or p.get("inline_data") or {}).get("data")
                        if data:
                            with Image.open(BytesIO(base64.b64decode(data))) as got:
                                ImageOps.fit(got.convert("RGB"), size, Image.LANCZOS).save(out)
                            return model
                    continue  # safety block / text only: next model
                if r.status_code in (401, 403):
                    await _refused(kid, model, daily=False)
                    gemini.mark_key_spent(key, forever=True)
                    break
                await _refused(kid, model, daily=_daily_429(r) or r.status_code == 429)
    return ""
