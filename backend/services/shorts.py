"""9:16 teaser Short of a finished video (owner 2026-10-25: "can the same video be 9:16 for YouTube Shorts & Instagram
and 16:9 for YouTube" → a 60-90 s teaser, frames redrawn natively in 9:16).

The teaser is a derived story: the opening segments of the approved script (from the hook on, consecutive so the
narration stays continuous), cut at the best cliffhanger inside the length window, re-rendered by the normal pipeline
at 9:16 — native vertical stills from the same scene text, the ORIGINAL character portraits (same faces), the full
QC / repair ladder, narration in the same voice. It ends with a spoken "full story on the channel" card, then the
tagline and the end card. The script is locked (imported_verbatim): no rewriting, no storyline / virality gates —
a teaser is deliberately incomplete; picture and sound checks still apply.
"""
import copy
import re
from pathlib import Path

from db import db
from models import utcnow
from services.ocr import MEDIA_ROOT

MIN_S, MAX_S = 55.0, 90.0
CLIFF = re.compile(r"(\?|लेकिन|परंतु|किंतु|तभी|अचानक|पर किसे पता था|कोई नहीं जानता था|आगे क्या हुआ|फिर जो हुआ|रहस्य)")
TEASER_CTA = "आगे क्या हुआ? पूरी कथा देखने के लिए हमारे चैनल पर पूरा वीडियो देखिए।"
KEEP = ("voiceover", "visual", "video_prompt", "image_prompt", "frame_text", "crowd", "cast", "beat", "shot", "camera",
        "emotion", "music_mood", "sfx", "voice", "storyboard", "pace")


def _seconds(sid: str, i: int, chunk: dict) -> float:
    from services import media
    clip = MEDIA_ROOT / "clips" / sid / f"{i:02d}.mp4"
    if clip.exists():
        return media.ffprobe_duration(clip) or 8.0
    return max(4.0, len(str(chunk.get("voiceover") or "").split()) / 2.4)


def select(story: dict) -> list:
    """Indexes of consecutive segments from the hook, ending on the best cliffhanger within MIN_S..MAX_S."""
    sid = story["_id"]
    chunks = (story.get("script") or {}).get("chunks") or []
    picked, total, best = [], 0.0, None
    for i, c in enumerate(chunks):
        if (c or {}).get("excluded"):
            continue
        d = _seconds(sid, i, c)
        if total + d > MAX_S and picked:
            break
        picked.append(i)
        total += d
        if total >= MIN_S and (CLIFF.search(str(c.get("voiceover") or "")) or c.get("beat") == "twist"):
            best = len(picked)   # the latest cliffhanger that fits keeps the most story
    return picked[:best] if best else picked


async def create(story_id: str) -> dict:
    s = await db.stories.find_one({"_id": story_id})
    if not s or not (s.get("script") or {}).get("chunks"):
        raise ValueError("story has no script")
    from services import studio_repair
    idx = select(s)
    if not idx:
        raise ValueError("no segments to make a Short from")
    src = s["script"]["chunks"]
    chunks = [{k: copy.deepcopy(src[i][k]) for k in KEEP if k in src[i]} for i in idx]
    # the ORIGINAL portraits so the Short shows the same faces as the long video
    refs = dict(s.get("library_refs") or {})
    for c in s.get("characters") or []:
        cid = c.get("id")
        if cid and cid not in refs:
            p = studio_repair.portrait(story_id, cid, s)
            if p:
                refs[cid] = str(p)
    clip_src = set(s.get("clip_scenes") or [])
    teaser_secs = round(sum(_seconds(story_id, i, src[i]) for i in idx))
    doc = {k: copy.deepcopy(s.get(k)) for k in ("channel_id", "owner_id", "title_hindi", "title_english", "category",
                                                 "characters", "setting", "moral", "emotional_tone", "visual_style",
                                                 "clip_engine", "clip_cloud_model", "character_sheet", "source_text")}
    import secrets as _sec
    tid = _sec.token_hex(12)
    render = {**(s.get("render") or {}), "aspect": "9:16"}
    doc.update({
        "_id": tid, "teaser_of": story_id, "library_refs": refs, "render": render, "mode": s.get("mode") or "clip",
        "clip_coverage": s.get("clip_coverage") or "mix",
        "clip_scenes": [k for k, i in enumerate(idx) if i in clip_src],
        "target_seconds": teaser_secs, "status": "script_ready", "stage": "Short ready to render",
        "source": f"9:16 teaser of {story_id} (segments {idx[0] + 1}-{idx[-1] + 1})",
        "script": {"chunks": chunks, "imported_verbatim": True,
                   "title_hindi": (s.get("script") or {}).get("title_hindi") or s.get("title_hindi"),
                   "title_english": (s.get("script") or {}).get("title_english") or s.get("title_english"),
                   "editor": {"factual_ok": True, "notes": ["teaser cut from an approved script"]}},
        "metadata": {**(s.get("metadata") or {}),
                     "title": ((s.get("metadata") or {}).get("title") or s.get("title_english") or "")[:90] + " #shorts"},
        "created_at": utcnow(), "updated_at": utcnow(),
    })
    await db.stories.insert_one(doc)
    await db.stories.update_one({"_id": story_id}, {"$set": {"short_id": tid}})
    return {"short_id": tid, "segments": [i + 1 for i in idx], "seconds": teaser_secs}
