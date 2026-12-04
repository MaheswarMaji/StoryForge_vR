"""Selectable subtitles on YouTube (owner 2026-11-21: "keep Hindi English subtitles in choice"): every uploaded video
gets two caption tracks — its narration language and a translation (Hindi videos: Hindi + English; English videos:
English + Hindi). The burned-in karaoke captions stay; these are the CC tracks a viewer switches on or changes.

Timing comes from the final video itself: scene positions (scene clip lengths minus the dissolves, as
services/shorts_cut.timeline) and, inside each scene, where its narration audio actually has speech. Cue text is the
scene's narration cut at sentence / clause ends into lines of at most ~42 characters, at most two lines per cue.

Files: media/subs/<story>.<lang>.srt; record: story.media.subtitles = {lang: {file, caption_id, uploaded_at}}."""
import asyncio
import json
import os
import re
from pathlib import Path

from db import db
from models import utcnow
from services.ocr import MEDIA_ROOT

LANG_NAME = {"hi": "हिन्दी", "en": "English", "bn": "বাংলা"}
PAIR = {"hi": "en", "en": "hi", "bn": "en"}
MAX_LINE = 42


def _ts(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(int(t * 1000), 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def pieces(text: str, max_chars: int = MAX_LINE * 2) -> list:
    """Narration → cue texts: sentence ends first, then clause commas, then words; each <= max_chars."""
    text = " ".join(str(text or "").split())
    out = []
    for sent in re.findall(r"[^।!?.…]+[।!?.…]*['\"”’]?", text) or [text]:
        sent = sent.strip()
        while len(sent) > max_chars:
            cut = max(sent.rfind(",", 0, max_chars), sent.rfind(" ", 0, max_chars))
            cut = cut if cut > max_chars // 3 else max_chars
            out.append(sent[:cut + 1].strip())
            sent = sent[cut + 1:].strip()
        if sent:
            out.append(sent)
    merged = []  # a cue of a word or two ("अरे!") flashes by: it joins the next piece when both fit
    for p in out:
        if merged and len(merged[-1]) < 16 and len(merged[-1]) + 1 + len(p) <= max_chars:
            merged[-1] = f"{merged[-1]} {p}"
        else:
            merged.append(p)
    return merged


def two_lines(cue: str) -> str:
    if len(cue) <= MAX_LINE:
        return cue
    mid = len(cue) // 2
    k = min((i for i, ch in enumerate(cue) if ch == " "), key=lambda i: abs(i - mid), default=-1)
    return cue if k < 0 else cue[:k] + "\n" + cue[k + 1:]


def cues_for(scenes: list) -> list:
    """scenes = [{start, end, text, speech: [(a, b)] relative to the scene}] → [(t0, t1, text)]."""
    cues = []
    for sc in scenes:
        parts = pieces(sc["text"])
        if not parts:
            continue
        speech = sc.get("speech") or [(0.0, sc["end"] - sc["start"])]
        a0, b0 = speech[0][0], speech[-1][1]
        span = max(0.5, b0 - a0)
        total = sum(len(p) for p in parts)
        t = sc["start"] + a0
        for p in parts:
            d = span * len(p) / total
            cues.append((t, min(t + d, sc["end"]), p))
            t += d
    return cues


def srt(cues: list) -> str:
    return "\n".join(f"{n}\n{_ts(a)} --> {_ts(b)}\n{two_lines(text)}\n" for n, (a, b, text) in enumerate(cues, 1))


async def scene_layout(story: dict) -> list:
    """[{i, start, end, text, speech}] for the final video's scenes."""
    from services import captions, media, render_opts, shorts_cut
    from services.limits import render_chunks
    import pipeline
    sid = story["_id"]
    chunks = render_chunks(story)
    durations = {}
    for i, c in enumerate(chunks):
        p = MEDIA_ROOT / "clips" / sid / f"{i:02d}.mp4"
        if not c.get("excluded") and p.is_file():
            durations[i] = media.ffprobe_duration(p)
    channel = await db.channels.find_one({"_id": story.get("channel_id")}) or {}
    tl = shorts_cut.timeline(story, durations, pipeline._transition(render_opts.resolve(story, channel)))
    out = []
    for x in tl:
        aud = MEDIA_ROOT / "audio" / sid / f"{x['i']:02d}.mp3"
        speech = None
        if aud.is_file():
            speech = await asyncio.to_thread(captions.speech_regions, aud, media.ffprobe_duration(aud))
        out.append({"i": x["i"], "start": x["start"], "end": x["end"] - x["t"],
                    "text": str(chunks[x["i"]].get("voiceover") or ""), "speech": speech})
    edition = story.get("media", {}).get("approved_edition") or {}
    cuts = edition.get("omitted") or []
    if cuts:
        skipped = {cut["scene"] for cut in cuts}
        out = [scene for scene in out if scene["i"] + 1 not in skipped]
        for scene in out:
            shift = sum(cut["end"] - cut["start"] for cut in cuts if cut["end"] <= scene["start"])
            scene["start"] -= shift
            scene["end"] -= shift
    speed = edition.get("speed", 1)
    if speed != 1:
        for scene in out:
            scene["start"] /= speed
            scene["end"] /= speed
            if scene["speech"]:
                scene["speech"] = [(a / speed, b / speed) for a, b in scene["speech"]]
    return out


TRANSLATE_SYSTEM = ("You translate narration of a storytelling video for subtitles. Keep names, keep meaning and tone, "
                    "natural spoken {target}, one entry per input line, same numbering. Return JSON only.")


async def translate(lines: list, source: str, target: str) -> dict:
    """{i: translation} — local model first, in chunks of 20 lines."""
    from services import llm
    name = {"hi": "Hindi", "en": "English", "bn": "Bengali"}
    out = {}
    for k in range(0, len(lines), 20):
        part = lines[k:k + 20]
        prompt = (f"Translate from {name.get(source, source)} to {name.get(target, target)}.\n"
                  f'Return {{"lines": [{{"i": 0, "text": "..."}}]}}\n\nLINES:\n'
                  f"{json.dumps([{'i': i, 'text': t} for i, t in part], ensure_ascii=False)}")
        system = TRANSLATE_SYSTEM.format(target=name.get(target, target))
        try:  # Gemini first (its own quota path); the shared local model timed out on 2026-11-21
            from services import gemini_text
            res = await gemini_text.json_call("subtitles", system, prompt)
        except Exception as e:
            print(f"[subtitles] Gemini translation unavailable ({str(e)[:100]}) — local model", flush=True)
            res = await llm.ask_json(system, prompt, session="subtitle-translate", retries=1, prefer_local=True,
                                     model=os.environ.get("OLLAMA_SCRIPT_MODEL", ""))
        if isinstance(res, list):
            res = {"lines": res}
        for row in (res or {}).get("lines") or []:
            if isinstance(row, dict) and isinstance(row.get("i"), int) and str(row.get("text") or "").strip():
                out[row["i"]] = " ".join(str(row["text"]).split())
    return out


async def build(story_id: str) -> dict:
    """Write both SRT files. Returns {lang: path}."""
    s = await db.stories.find_one({"_id": story_id})
    lang = str(s.get("language") or (s.get("script") or {}).get("language") or "hi").split("-")[0]
    layout = await scene_layout(s)
    files = {}
    d = MEDIA_ROOT / "subs"
    d.mkdir(parents=True, exist_ok=True)
    files[lang] = d / f"{story_id}.{lang}.srt"
    files[lang].write_text(srt(cues_for(layout)), encoding="utf-8")
    other = PAIR.get(lang)
    if other:
        tr = await translate([(sc["i"], sc["text"]) for sc in layout], lang, other)
        missing = [sc["i"] + 1 for sc in layout if sc["i"] not in tr]
        if missing:
            raise RuntimeError(f"translation missing for scenes {missing[:10]}")
        files[other] = d / f"{story_id}.{other}.srt"
        files[other].write_text(srt(cues_for([{**sc, "text": tr[sc["i"]]} for sc in layout])), encoding="utf-8")
    return files


def _upload(video_id: str, lang: str, path: Path, replace_id: str = "") -> str:
    from googleapiclient.http import MediaFileUpload
    from services import social
    yt = social._yt_client()
    body = {"snippet": {"videoId": video_id, "language": lang, "name": LANG_NAME.get(lang, lang), "isDraft": False}}
    media = MediaFileUpload(str(path), mimetype="application/octet-stream")
    if replace_id:
        return yt.captions().update(part="snippet", body={"id": replace_id, **body}, media_body=media).execute()["id"]
    return yt.captions().insert(part="snippet", body=body, media_body=media).execute()["id"]


async def make_and_upload(story_id: str, publisher_id: str = "") -> dict:
    from services import shorts_cut
    s = await db.stories.find_one({"_id": story_id})
    vid = shorts_cut.long_video_id(s, publisher_id)
    if not vid:
        raise RuntimeError("the video is not on YouTube")
    files = await build(story_id)
    have = (s.get("media") or {}).get("subtitles") or {}
    rec = {}
    for lang, path in files.items():
        cid = await asyncio.to_thread(_upload, vid, lang, path, (have.get(lang) or {}).get("caption_id", ""))
        rec[f"media.subtitles.{lang}"] = {"file": f"/api/media/subs/{path.name}", "caption_id": cid,
                                          "uploaded_at": utcnow().isoformat()}
    await db.stories.update_one({"_id": story_id}, {"$set": rec})
    return {k.split(".")[-1]: v["caption_id"] for k, v in rec.items()}


async def tick() -> dict:
    """Queue subtitles for uploaded videos that have none (one at a time; the local model translates)."""
    from job_queue import enqueue
    doc = (await db.settings.find_one({"key": "subtitles"})) or {}
    if not doc.get("enabled", False):  # switched on after the API restart that loads the job handler
        return {}
    from services import daily_publish
    for t in await daily_publish.targets():
        pub = t["publisher_id"]
        q = {"$or": [{"publish.youtube.video_id": {"$exists": True}},
                     {f"publish_by.{pub}.youtube.video_id": {"$exists": True}}],
             "media.subtitles": {"$exists": False}}
        if t["channel_ids"]:
            q["channel_id"] = {"$in": t["channel_ids"]}
        s = await db.stories.find_one(q, {"_id": 1}, sort=[("updated_at", -1)])
        if s:  # one at a time overall (the translation runs on a model)
            return {"subtitles": await enqueue("subtitles", s["_id"], "Subtitles: two languages",
                                               payload={"publisher_id": pub})}
    return {}
