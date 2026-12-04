"""Director agent (owner approval 2026-10-21): the director's job, in-build, before anything reaches the final version.

  1. storyboard(story)  — after the script: ONE call turns the narration into a shot list (visible event, blocking,
     per-character props, location/time, shot + camera, SFX, one visible action per narration sentence); then
     deterministic shot-grammar rules adjust it. Never blocks: on any failure the writer's script is kept.
  2. review_still(...)   — before animation: does the still show the storyboarded event with the right people?
     At most ONE directed regeneration per scene and at most MAX_FIX_SHARE of a video's scenes; the new still must pass
     character QC or the previous still is restored (nothing that works is lost).
  Rough-cut pacing checks live in services/video_qc (advisory).

Model: DIRECTOR_MODEL=gemini (default; cheap flash model, vision for dailies) with a daily call cap, falling back to
the local models (text: Ollama main model on CPU; images: the local vision model) — or =local / =off.
"""
import base64
import json
import math
import os
import re
from datetime import datetime
from pathlib import Path

import httpx

from db import db
from services import scene_direction, sfx, shots

MODE = os.environ.get("DIRECTOR_MODEL", "gemini").strip().lower()
DAILY_CAP = int(os.environ.get("DIRECTOR_DAILY_CALLS", "400"))
MAX_FIX_SHARE = float(os.environ.get("DIRECTOR_MAX_FIX_SHARE", "0.4"))
SYSTEM = ("You are an experienced film director and storyboard artist for short, gripping, devotional and folk-story "
          "animated videos. You turn narration into precise, varied, visual shots. You respond with valid JSON only.")


# ---------- model access (bounded, logged, with fallback) ----------
# Gemini's quota is reserved for the story (owner 2026-10-24: "use the Gemini daily limit for the script"). On render
# days ~180 storyboard / dailies calls went first and Google refused the key after 28 calls on 2026-10-23, so the script
# fell back to the weak local writer. Story work may use the whole cap; everything else only a small share.
STORY_SESSIONS = {"script", "plan-cast", "rewrite", "native-script", "editor", "virality-critic", "story-flow",
                  "script-outline", "script-section", "improve"}
OTHER_CAP = int(os.environ.get("DIRECTOR_OTHER_DAILY", "40"))
# Gemini for writing the story and rewriting it (2026-11-07) — these may use the whole daily budget …
CLOUD_SESSIONS = {"script", "rewrite", "plan-cast", "native-script", "script-outline", "script-section", "improve",
                  "plan-topics", "verify-topic",
                  "channel-learn"}  # the channel's own YouTube results → playbook (services/channel_learning, 2026-11-12)  # topics: Gemini only, sourced and verified (2026-11-11)
# … and for the script checks too (owner 2026-11-07: "use gemini call for checks too to reduce local processing time":
# the local fact check took 1-2 h and one storyline confirmation 45 min on the shared CPU), but only while the day's
# budget is below CHECK_SHARE, so writing always keeps the rest; past it the checks run locally as before
CHECK_SESSIONS = {"editor", "story-flow", "virality-critic",
                  # the rest of the text planning too (owner 2026-11-07: everything textual from Gemini): the storyboard
                  # ("director" — the only image-free call left on that session), the still-moment text for all scenes
                  # in one call (frame_text), the publishing metadata
                  "director", "frame-text", "meta"}
CHECK_SHARE = float(os.environ.get("GEMINI_CHECK_SHARE", "0.7"))


def _quota_day() -> str:
    """Google's free-tier day resets at midnight Pacific (~07:00-08:00 UTC)."""
    from datetime import timedelta
    return (datetime.utcnow() - timedelta(hours=8)).strftime("%Y-%m-%d")


async def _count_call(story: bool = True, share: float = 1.0, session: str = "") -> bool:
    day = _quota_day()
    doc = await db.settings.find_one({"key": "director_usage"}) or {}
    if (doc.get("exhausted") or "") == day:
        return False  # Google said the daily quota is used up — every further call would only be refused
    used = int((doc.get("calls") or {}).get(day, 0))
    from services import gemini
    keys = max(1, len([k for k in gemini.gemini_keys() if gemini._SPENT.get(k) != "forever"]))  # cap is per free key
    if used >= (DAILY_CAP if story else OTHER_CAP) * keys * share:
        return False
    await db.settings.update_one({"key": "director_usage"}, {"$inc": {f"calls.{day}": 1,
                                                                     f"sessions.{day}.{session or 'other'}": 1}}, upsert=True)
    return True


async def _mark_exhausted(err: str):
    if any(k in err for k in ("PerDay", "per day", "perDay", "daily", "RESOURCE_EXHAUSTED")) and "429" in err:
        await db.settings.update_one({"key": "director_usage"}, {"$set": {"exhausted": _quota_day()}}, upsert=True)
        print(f"[director] Gemini daily quota exhausted — local models until Google resets it", flush=True)


# judgements must give the same answer twice: at 0.4 the storyline check passed the owner's package at 21:30 and failed
# the unchanged script at 23:10 (2026-10-24). Checks run at temperature 0; writing keeps 0.4.
JUDGE_SESSIONS = {"story-flow", "virality-critic"}


# Google's free tier (measured 2026-11-12 from its 429 details): 20 requests per day per PROJECT per MODEL
# (GenerateRequestsPerDayPerProjectPerModel-FreeTier), i.e. ~60/day per key with 3 models. Counted per request here —
# the old per-call counter could not see retries, timeouts or which model was used up.
PER_MODEL_DAY = int(os.environ.get("GEMINI_PER_MODEL_DAY", "20"))


def _key_id(key: str) -> str:
    import hashlib
    return hashlib.sha256(key.encode()).hexdigest()[:8]


async def _requests_used() -> dict:
    doc = await db.settings.find_one({"key": "gemini_requests"}) or {}
    return (doc.get("days") or {}).get(_quota_day()) or {}


async def _count_request(kid: str, model: str, spent: bool = False):
    day = _quota_day()
    f = f"days.{day}.{kid}:{model.replace('.', '_')}"
    if spent:
        await db.settings.update_one({"key": "gemini_requests"}, {"$max": {f: PER_MODEL_DAY}}, upsert=True)
    else:
        await db.settings.update_one({"key": "gemini_requests"}, {"$inc": {f: 1}}, upsert=True)


async def _gemini(system: str, prompt: str, images: list = None, temperature: float = 0.4) -> dict:
    from services import gemini
    if not gemini.gemini_key():
        raise RuntimeError("no Gemini key")
    parts = [{"text": prompt}]
    for p in images or []:
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(_jpeg(p)).decode()}})
    body = {"system_instruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": temperature, "responseMimeType": "application/json", "maxOutputTokens": 60000}}
    import asyncio
    last = ""
    # a 30-48 scene script takes Gemini several minutes; 120 s read timeouts showed up as "gemini unavailable ()"
    async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=30)) as c:
        # several free keys (2026-11-07): a key whose every model answers 429 has used its daily quota → the next key
        while gemini.gemini_key():
            key = gemini.gemini_key()
            used = await _requests_used()
            kid = _key_id(key)
            # a few requests per key stay held for the Gemini repair (services/gemini_repair.script_cap, 2026-11-21:
            # the scripts used every model of every key to 20/20 and a repair would never get one)
            from services.gemini_repair import script_cap
            models = [m for m in gemini.TEXT_MODELS
                      if used.get(f"{kid}:{m.replace('.', '_')}", 0) < min(PER_MODEL_DAY, script_cap(used, kid, m))]
            if not models:  # every model of this key has had its 20 requests today (Google's free-tier unit)
                gemini.mark_key_spent(key)
                continue
            for round_ in range(2):  # one retry round: 503 "high demand" / a per-minute 429 is usually gone soon
                statuses, daily = [], []
                for model in models:
                    try:
                        r = await c.post(f"{gemini.BASE}/models/{model}:generateContent?key={key}", json=body)
                    except httpx.TimeoutException:
                        # Google usually finishes and COUNTS a request the client gave up on: never re-sent
                        await _count_request(kid, model)
                        raise RuntimeError(f"{model}: read timeout (request counted, not retried)")
                    if r.status_code == 200:
                        await _count_request(kid, model)
                        cand = (r.json().get("candidates") or [{}])[0]
                        txt = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or [])
                        if not txt.strip():
                            # an answer without text (safety block, length cut — finishReason): the next model, not a
                            # KeyError 'parts' that deferred Prahlad's script (2026-11-12)
                            last = f"{model}: empty answer ({cand.get('finishReason', '?')})"
                            statuses.append(200)
                            daily.append(False)
                            continue
                        from services.llm import parse_json
                        return parse_json(txt)
                    statuses.append(r.status_code)
                    daily.append(r.status_code == 429 and any(k in r.text for k in ("PerDay", "per day", "perDay")))
                    if daily[-1]:
                        await _count_request(kid, model, spent=True)  # this model's 20 are gone for today
                    last = f"{model}: {r.status_code} {r.text[:120]}".replace(key, "<key>")
                    if r.status_code in (401, 403):
                        break
                    if r.status_code not in (429, 500, 503):
                        raise RuntimeError(last)
                if statuses[-1] in (401, 403):
                    gemini.mark_key_spent(key, forever=True)  # suspended / invalid key
                    break
                if all(daily):
                    gemini.mark_key_spent(key)  # every model: daily quota used → the next key
                    break
                await asyncio.sleep(15)
            else:
                raise RuntimeError(last)  # 5xx / per-minute limits twice on this key: not a daily-quota matter
    raise RuntimeError(last or "no Gemini key with quota left today")


# ---------- paid key: fallback for WRITING once the free keys are used up (owner 2026-12-04: "If free quota is
# exhausted, keep paid key as fall back") — costed from Google's token counts, recorded in
# its own ledger and ceilings (text_ledger.json below) — the image budget in tools/paid_repair.py is never touched ----------
PAID_TEXT_MODEL = os.environ.get("GEMINI_PAID_TEXT_MODEL", "gemini-3.1-flash-lite")
# USD per 1M tokens — deliberately at or above list price (thinking tokens are billed as output)
PAID_TEXT_PRICE = {"in": float(os.environ.get("GEMINI_PAID_TEXT_USD_IN", "0.30")),
                   "out": float(os.environ.get("GEMINI_PAID_TEXT_USD_OUT", "2.50"))}
PAID_TEXT_DAY_INR = float(os.environ.get("GEMINI_PAID_TEXT_DAY_INR", "25"))
PAID_TEXT_MONTH_INR = float(os.environ.get("GEMINI_PAID_TEXT_MONTH_INR", "250"))


# its OWN ledger (owner 2026-12-04: the paid key's image generation and repairs must not change): text spend never
# touches tools/paid_repair's ledger, so the image budget, caps and allowances are exactly as before
TEXT_LEDGER = Path(os.environ.get("GEMINI_PAID_TEXT_LEDGER",
                                  "/home/siddhesh/apps/storyforge/storage/gemini_paid/text_ledger.json"))


def _text_ledger(change):
    import fcntl
    import tempfile
    TEXT_LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with TEXT_LEDGER.with_suffix(".lock").open("a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        rows = json.loads(TEXT_LEDGER.read_text()) if TEXT_LEDGER.exists() else []
        result = change(rows)
        with tempfile.NamedTemporaryFile(mode="w", dir=TEXT_LEDGER.parent, delete=False) as tmp:
            json.dump(rows, tmp, indent=1)
        os.replace(tmp.name, TEXT_LEDGER)
        return result


def paid_text_room() -> float:
    """₹ the paid text fallback may still spend now (0 = off / over a ceiling)."""
    if os.environ.get("GEMINI_PAID_TEXT_FALLBACK", "1") != "1" or not os.getenv("GEMINI_API_KEY_Paid", "").strip():
        return 0.0

    def room(rows):
        today, mon = datetime.utcnow().strftime("%Y-%m-%d"), datetime.utcnow().strftime("%Y-%m")
        day = sum(r["inr"] for r in rows if r.get("day") == today)
        month = sum(r["inr"] for r in rows if r.get("month") == mon)
        return max(0.0, min(PAID_TEXT_DAY_INR - day, PAID_TEXT_MONTH_INR - month))
    return _text_ledger(room)


async def _gemini_paid(system: str, prompt: str, temperature: float, session: str) -> dict:
    import uuid
    from tools import paid_repair as pr
    if paid_text_room() < 2.0:
        raise RuntimeError("paid text fallback: daily/monthly ceiling reached")
    key = os.getenv("GEMINI_API_KEY_Paid", "").strip()
    from services import gemini
    body = {"system_instruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature, "responseMimeType": "application/json", "maxOutputTokens": 60000}}
    async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=30)) as c:
        r = await c.post(f"{gemini.BASE}/models/{PAID_TEXT_MODEL}:generateContent?key={key}", json=body)
    u = (r.json() if r.headers.get("content-type", "").startswith("application/json") else {}).get("usageMetadata") or {}
    tin = int(u.get("promptTokenCount") or 0)
    tout = int(u.get("candidatesTokenCount") or 0) + int(u.get("thoughtsTokenCount") or 0)
    if r.status_code == 200 and not (tin or tout):
        tin, tout = len(system + prompt) // 3, 8000  # no usage reported: book a safe guess
    cost = (tin * PAID_TEXT_PRICE["in"] + tout * PAID_TEXT_PRICE["out"]) / 1e6 * pr.INR_PER_USD
    if cost > 0:
        _text_ledger(lambda rows: rows.append({
            "id": uuid.uuid4().hex, "month": datetime.utcnow().strftime("%Y-%m"), "day": datetime.utcnow().strftime("%Y-%m-%d"),
            "model": PAID_TEXT_MODEL, "what": f"text:{session}", "inr": round(cost, 4), "purpose": "text",
            "state": "done", "story": "", "repair_id": "", "request_id": "", "tokens_in": tin, "tokens_out": tout}))
    print(f"[director] PAID key ({PAID_TEXT_MODEL}) for {session}: {r.status_code}, {tin}+{tout} tokens, ₹{cost:.2f}",
          flush=True)
    if r.status_code != 200:
        raise RuntimeError(f"paid {PAID_TEXT_MODEL}: {r.status_code} {r.text[:120]}".replace(key, "<key>"))
    cand = (r.json().get("candidates") or [{}])[0]
    txt = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or [])
    if not txt.strip():
        raise RuntimeError(f"paid {PAID_TEXT_MODEL}: empty answer ({cand.get('finishReason', '?')})")
    from services.llm import parse_json
    return parse_json(txt)


def _jpeg(path) -> bytes:
    from io import BytesIO
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((768, 768))
        b = BytesIO()
        im.save(b, "JPEG", quality=85)
        return b.getvalue()


class CloudUnavailable(RuntimeError):
    """The strong model is unavailable and the caller asked not to degrade to a local model (it defers instead)."""


_LAST_CALL = [0.0]
MIN_INTERVAL = float(os.environ.get("DIRECTOR_MIN_INTERVAL_S", "6"))   # ≤ ~10 calls/min: bursts tripped Gemini's 429s


async def _paced_gemini(system: str, prompt: str, images: list = None, temperature: float = 0.4) -> dict:
    """Gemini with pacing and patient 429/503 back-off (15 s, 45 s, 120 s) before giving up."""
    import asyncio
    import time
    last = None
    for wait in (0, 15, 45, 120):
        if wait:
            await asyncio.sleep(wait)
        gap = MIN_INTERVAL - (time.monotonic() - _LAST_CALL[0])
        if gap > 0:
            await asyncio.sleep(gap)
        _LAST_CALL[0] = time.monotonic()
        try:
            return await _gemini(system, prompt, images, temperature)
        except Exception as e:
            last = e
            if "429" in str(e) and any(k in str(e) for k in ("PerDay", "per day", "perDay")):
                break  # the daily quota is gone: retries would only be refused (and counted)
            # transient network errors are retried too: the Tailscale resolver drops lookups now and then
            # ("Name or service not known" ×8 on 2026-10-22)
            if "not retried" in str(e) or not any(c in f"{type(e).__name__} {e}" for c in (
                    "429", "503", "500", "high demand", "RESOURCE_EXHAUSTED", "Name or service not known",
                    "Temporary failure", "ConnectError", "ConnectTimeout")):
                break  # a read timeout is NOT retried: Google already counted it
    raise RuntimeError(str(last)[:300])


async def ask(prompt: str, images: list = None, schema: dict = None, system: str = None, local_session: str = "director",
              require_cloud: bool = False, local: bool = True, reasoning: bool = False, fast: bool = False) -> dict:
    """Director call: Gemini (paced, patient back-off) when enabled and under the daily cap; else the local models —
    unless require_cloud, for creative work where a local fallback produced unusable output (2026-10-22: 9-scene
    Hinglish scripts for 7-minute targets, look-alike casts): then CloudUnavailable, and the caller defers."""
    # the free Gemini quota (~65 calls/day) is for WRITING only (owner 2026-11-07: "scripts generated from free gemini
    # calls"): checks (storyline labels ×6-10 per script, virality critic) and storyboard/dailies spent it first and the
    # script fell back to the local writer (Satrujit's flat dialogue). Judgements run locally, at temperature 0 as before.
    writing, check = local_session in CLOUD_SESSIONS, local_session in CHECK_SESSIONS
    temp = 0.0 if local_session in JUDGE_SESSIONS else 0.4
    if MODE == "gemini" and (writing or check) and not images \
            and await _count_call(story=True, share=1.0 if writing else CHECK_SHARE, session=local_session):
        try:
            return await _paced_gemini(system or SYSTEM, prompt, images, temperature=temp)
        except Exception as e:
            await _mark_exhausted(str(e))
            if writing and _quota_gone(str(e)):
                try:
                    return await _gemini_paid(system or SYSTEM, prompt, temp, local_session)
                except Exception as pe:
                    print(f"[director] paid fallback unavailable ({str(pe)[:120]})", flush=True)
            defer = require_cloud and (not local or not _local_creative_ok(images))
            print(f"[director] gemini unavailable ({type(e).__name__}: {str(e)[:120]})"
                  + (" — deferring" if defer else " — local model"), flush=True)
            if defer:
                raise CloudUnavailable(str(e)[:200])
    elif MODE == "gemini" and writing and not images and paid_text_room() >= 2.0:
        # the free day's budget is used up: writing goes to the paid key instead of waiting a day
        try:
            return await _gemini_paid(system or SYSTEM, prompt, temp, local_session)
        except Exception as pe:
            print(f"[director] paid fallback unavailable ({str(pe)[:120]})", flush=True)
            if require_cloud and (not local or not _local_creative_ok(images)):
                raise CloudUnavailable(str(pe)[:200])
    elif require_cloud and (not local or not _local_creative_ok(images)):
        raise CloudUnavailable("director model off or over its daily cap")
    if images:
        from services import vision_qc
        return await vision_qc._ask(images, SYSTEM, prompt, schema or {"type": "object"}, max_tokens=500)
    from services.llm import ask_json
    return await ask_json(system or SYSTEM, prompt, session=local_session, reasoning=reasoning, fast=fast)


def _quota_gone(err: str) -> bool:
    """The free keys cannot answer today (daily quota / no key left) — not a transient error."""
    return any(k in err for k in ("no Gemini key", "quota left today", "PerDay", "per day", "perDay", "RESOURCE_EXHAUSTED"))


def _local_creative_ok(images) -> bool:
    """A validated local writing model (gemma3:27b, benchmarked 2026-10-22: correct Hindi and facts where qwen2.5:32b
    and llama3.1:8b failed) may stand in for Gemini on text work; the blocking script/cast gates still judge its output."""
    return not images and os.environ.get("SF_LOCAL_CREATIVE_OK", "0") == "1"


def enabled() -> bool:
    return MODE != "off"


# ---------- 1. storyboard ----------
def _roster(story: dict) -> list:
    return [{"id": c.get("id"), "name": c.get("name"), "look": scene_direction.signature(c, 180)}
            for c in story.get("characters") or [] if isinstance(c, dict)]


def _prompt(story: dict, chunks: list) -> str:
    scenes = [{"index": i, "beat": c.get("beat"), "narration": c.get("voiceover"), "writer_visual": c.get("video_prompt") or c.get("visual"),
               "cast": c.get("cast") or []} for i, c in enumerate(chunks)]
    return f"""Story: {story.get('title_english') or story.get('title_hindi') or ''}
CHARACTERS (use only these ids): {json.dumps(_roster(story), ensure_ascii=False)}
SCENES (narration may be Hindi; one scene ≈ 6-12 s): {json.dumps(scenes, ensure_ascii=False)}

Direct every scene as a film shot. Rules:
- "event": the ONE visible action of this moment, as the narration tells it (who does what to whom, where). Never a
  portrait, never characters standing in a row facing the camera.
- "blocking": the characters VISIBLE in the shot (ids from CHARACTERS, max 4), each with "position" (left, centre,
  right, foreground, background), "pose" and "gaze" (whom they look at). The antagonist must be visible in threat,
  fight and defeat scenes. A character merely mentioned is not visible.
- "props": what each visible character holds or does with the hands in this shot — taken from that character's own
  look (a character with fixed objects, e.g. a multi-armed deity, keeps exactly those objects in the same hands); never
  give one character another character's weapon or emblem; consistent with the previous scene.
- "location" and "time_of_day" — keep continuity between consecutive scenes unless the story moves.
- "shot": one of {", ".join(shots.SHOTS)}; "camera": one of {", ".join(shots.CAMERAS)}. Shot grammar: open with a
  striking hook (close / low_angle / extreme_close), establish a new location with a wide or full shot, go close for
  emotion, low_angle for power, high_angle for helplessness; never the same shot twice in a row; vary sizes.
- "sfx": 0-2 of {", ".join(list(sfx.TAGS)[:60])} actually heard in the shot.
- "beats": one short visible action per narration sentence, in order (what moves while that sentence is spoken).
Return ONLY JSON: {{"scenes": [{{"index": 0, "event": "", "blocking": [{{"id": "", "position": "", "pose": "", "gaze": ""}}],
"props": {{"<id>": ""}}, "location": "", "time_of_day": "", "shot": "", "camera": "", "sfx": [], "beats": []}}]}}"""


EMBLEMS = ("trident", "axe", "noose", "modak", "discus", "chakra", "conch", "mace", "gada", "bow", "flute", "veena",
           "lotus", "spear", "vel", "damaru", "sword", "thunderbolt", "vajra", "staff")


def _clean_props(story: dict, props: dict) -> dict:
    """Drop props that contradict a character's look: another character's emblem, or anything for a character whose
    hands are fixed by the bible ("exactly four arms: upper right hand an axe …" — the scene direction states those)."""
    looks = {c.get("id"): str(c.get("description") or "").lower() for c in story.get("characters") or []}
    out = {}
    for cid, v in (props or {}).items():
        if cid not in looks or not str(v).strip():
            continue
        look, text = looks[cid], str(v).lower()
        if "exactly" in look and "hand" in look:
            continue  # fixed per-hand objects come from the bible via the scene direction
        foreign = [w for w in EMBLEMS if w in text and w not in look and any(w in l for k, l in looks.items() if k != cid)]
        if not foreign:
            out[cid] = str(v)[:120]
    return out


def _merge(story: dict, chunks: list, board: list) -> int:
    ids = {c.get("id") for c in story.get("characters") or []}
    names = {c.get("id"): c.get("name") for c in story.get("characters") or []}
    applied = 0
    for e in board:
        try:
            i = int(e.get("index"))
        except (TypeError, ValueError):
            continue
        if not 0 <= i < len(chunks) or not str(e.get("event") or "").strip():
            continue
        ch = chunks[i]
        blocking = [b for b in e.get("blocking") or [] if isinstance(b, dict) and b.get("id") in ids][:4]
        if blocking:
            ch["cast"] = [b["id"] for b in blocking]
        stage = "; ".join(f"{names.get(b['id'], b['id'])} {b.get('position', '')}, {b.get('pose', '')}"
                          + (f", looking at {b['gaze']}" if b.get("gaze") else "") for b in blocking)
        props = "; ".join(f"{names.get(k, k)}: {v}" for k, v in _clean_props(story, e.get("props") or {}).items())
        where = ", ".join(x for x in (e.get("location"), e.get("time_of_day")) if x)
        ch["video_prompt"] = " ".join(x for x in (
            str(e["event"]).strip().rstrip(".") + ".", f"Staging: {stage}." if stage else "", f"Hands: {props}." if props else "",
            f"Setting: {where}." if where else "") if x)[:1500]
        if e.get("shot") in shots.SHOTS:
            ch["shot"] = e["shot"]
        if e.get("camera") in shots.CAMERAS:
            ch["camera"] = e["camera"]
        tags = [t for t in e.get("sfx") or [] if t in sfx.TAGS][:2]
        if tags:
            ch["sfx"] = tags
        beats = [str(b).strip() for b in e.get("beats") or [] if str(b).strip()][:4]
        if beats:
            ch["motion_beats"] = beats
        ch["storyboard"] = {k: e.get(k) for k in ("event", "blocking", "props", "location", "time_of_day")}
        applied += 1
    return applied


def grammar(chunks: list) -> list:
    """Deterministic shot grammar — adjusts in place, never loops. Returns the notes of what it changed."""
    notes = []
    if not chunks:
        return notes
    # scenes the storyboard/writer left without a framing get a varied rotation instead of the model's default
    # full-length line-up (owner review 2026-10-22: "characters are not framed properly")
    rotation = ("medium", "close", "over_shoulder", "full", "low_angle", "medium", "high_angle", "close")
    for i, ch in enumerate(chunks):
        if ch.get("shot") not in shots.SHOTS:
            ch["shot"] = rotation[i % len(rotation)] if ch.get("cast") else "wide"
            notes.append(f"scene {i + 1}: no framing → {ch['shot']}")
    if chunks[0].get("shot") not in ("close", "low_angle", "extreme_close", "dutch"):
        chunks[0]["shot"] = "close" if chunks[0].get("cast") else "wide"
        notes.append("scene 1: hook framing")
    prev_loc = None
    for i, ch in enumerate(chunks):
        loc = str((ch.get("storyboard") or {}).get("location") or "").strip().lower()
        if i and loc and loc != prev_loc and ch.get("shot") not in ("wide", "full", "birds_eye", "high_angle"):
            if not (i + 1 < len(chunks) and ch.get("group") is not None):
                ch["shot"] = "wide"
                notes.append(f"scene {i + 1}: new location → establishing wide")
        prev_loc = loc or prev_loc
        if (ch.get("beat") or "") in ("twist", "climax") and ch.get("shot") in ("wide", "birds_eye") and ch.get("cast"):
            ch["shot"] = "low_angle" if ch.get("beat") == "climax" else "close"
            notes.append(f"scene {i + 1}: {ch.get('beat')} → {ch['shot']}")
        if i and ch.get("shot") and ch.get("shot") == chunks[i - 1].get("shot"):
            alt = {"wide": "medium", "medium": "close", "close": "medium", "full": "medium", "low_angle": "medium"}
            ch["shot"] = alt.get(ch["shot"], "medium")
            notes.append(f"scene {i + 1}: same shot as previous → {ch['shot']}")
    return notes


async def storyboard(story: dict, chunks: list) -> dict:
    """Storyboard the script in place. Returns a summary; never raises."""
    if not enabled() or not chunks:
        return {"applied": 0, "reason": "director off"}
    for attempt in range(2):
        try:
            data = await ask(_prompt(story, chunks))
            board = data.get("scenes") if isinstance(data, dict) else None
            if board:
                n = _merge(story, chunks, board)
                notes = grammar(chunks)
                return {"applied": n, "of": len(chunks), "grammar": notes, "model": MODE}
        except Exception as e:
            print(f"[director] storyboard attempt {attempt + 1} failed: {str(e)[:160]}", flush=True)
    return {"applied": 0, "reason": "storyboard unavailable — writer's scenes kept", "grammar": grammar(chunks)}


# ---------- 2. dailies ----------
REVIEW_SCHEMA = {"type": "object", "required": ["shows_event", "problems"], "properties": {
    "shows_event": {"type": "boolean"}, "problems": {"type": "array", "items": {"type": "string"}}}}


async def review_still(story: dict, chunk: dict, frame: Path) -> dict:
    """{'ok': bool, 'problems': [...]} — does the still show the storyboarded moment with the right people?"""
    sb = chunk.get("storyboard") or {}
    if not sb.get("event") or not frame.exists():
        return {"ok": True, "skipped": True}
    names = {c.get("id"): c.get("name") for c in story.get("characters") or []}
    who = ", ".join(f"{names.get(b.get('id'), b.get('id'))} ({b.get('position', '')})" for b in sb.get("blocking") or [])
    prompt = (f"Storyboard for this shot: {sb['event']}\nVisible characters: {who or 'none'}\nSetting: {sb.get('location', '')}\n\n"
              "Judge ONLY whether the picture shows this moment: the right characters are present (no extra people), "
              "the main action is recognisable, and the setting fits. Ignore art style, colours, exact poses and small "
              "details. Return {\"shows_event\": true|false, \"problems\": [concrete problems, empty when it fits]}.")
    try:
        out = await ask(prompt, images=[frame], schema=REVIEW_SCHEMA)
    except Exception as e:
        return {"ok": True, "skipped": True, "error": str(e)[:160]}
    problems = [str(p) for p in out.get("problems") or [] if str(p).strip()][:4]
    return {"ok": bool(out.get("shows_event", True)), "problems": problems}


def fix_budget(n_scenes: int) -> int:
    return max(1, math.floor(n_scenes * MAX_FIX_SHARE))
