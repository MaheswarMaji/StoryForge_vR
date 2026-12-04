"""Shorts CUT from a video already on the channel — CPU only (owner 2026-11-21: "using cpu alone cut important hooks
or segments from uploaded videos and patch them into meaningful shorts for upload and attract viewers").

Unlike services/shorts (a teaser REDRAWN natively in 9:16 on the GPU), nothing is drawn or voiced here: the finished
16:9 video is cut at exact scene boundaries and re-framed for a phone with ffmpeg.

  timeline()  where every scene sits in the final video (scene clip lengths minus the dissolve overlaps — the same
              arithmetic as media._concat_dissolve), so a cut always starts and ends inside a scene's silent tail;
  windows()   every run of consecutive scenes 25-58 s long that ENDS on a finished sentence, scored for a strong
              opening (hook / twist / climax beat, a question, a cliffhanger word, strong emotion), a cliffhanger
              ending, animated scenes inside and a length near 45 s;
  choose()    the best non-overlapping windows (SHORTS_PER_VIDEO, default 3);
  render()    1080x1920: the scene picture large in the middle (centre 1240x1080 of the frame: the burned-in karaoke
              captions stay whole), the same picture blurred behind, a 2-line hook headline on top, a "full story" line
              at the bottom; music, voice and grade are the final video's own.

Shorts go up on their own slots (SHORTS_SLOTS, default 12:30 and 20:30 IST, at most two a day), each linking the full
video. Records: story.media.shorts_cut = [{n, scenes, start, end, headline, title, file, status, video_id, url}].
"""
import asyncio
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from db import db
from models import utcnow
from services.ocr import MEDIA_ROOT

IST = timezone(timedelta(hours=5, minutes=30))
MIN_S, TARGET_S, MAX_S = 25.0, 45.0, 58.0
OUT_W, OUT_H = 1080, 1920
FG_Y, FG_H = 520, 940          # the picture band: 1240x1080 centre crop scaled to 1080x940
STRONG_BEATS = {"hook": 3, "twist": 3, "climax": 3, "reveal": 3, "action": 2, "conflict": 2}
STRONG_EMOTIONS = {"fear", "anger", "rage", "shock", "surprise", "terror", "mystery", "tension", "suspense", "awe",
                   "arrogance", "despair", "grief", "horror", "fury", "defiance"}
CLIFF = re.compile(r"(\?|लेकिन|परंतु|किंतु|तभी|अचानक|पर किसे पता था|कोई नहीं जानता|आगे क्या हुआ|फिर जो हुआ|रहस्य|"
                   r"but\b|suddenly|no one knew|secret|what happened next)", re.I)
SENTENCE_END = re.compile(r"[।!?.…|]\s*['\"”’)]*\s*$")
CTA = {"hi": "पूरी कथा चैनल पर देखें", "en": "Full story on the channel", "bn": "পুরো গল্প চ্যানেলে দেখুন"}
LINK_LINE = {"hi": "पूरी कथा यहाँ देखें", "en": "Watch the full story", "bn": "পুরো গল্প দেখুন"}


def per_video() -> int:
    return int(os.environ.get("SHORTS_PER_VIDEO", "3"))


def slots() -> list:
    return [s.strip() for s in os.environ.get("SHORTS_SLOTS", "12:30,20:30").split(",") if s.strip()]


def long_video_id(story: dict, publisher: str = "") -> str:
    """The full video's YouTube id on the publishing account ('' when it is not on YouTube)."""
    by = ((story.get("publish_by") or {}).get(publisher) or {}).get("youtube") if publisher else None
    return str((by or (story.get("publish") or {}).get("youtube") or {}).get("video_id") or "")


# ── where each scene is in the final video ─────────────────────────────────────────────────────────────────────────
def timeline(story: dict, durations: dict, transition: float) -> list:
    """[{i, start, end, dur}] for the scenes in the final video, in order. durations = {scene index: clip seconds} of
    the scenes assembled (excluded scenes absent). Each scene's own picture runs [start, end]; the dissolve into the
    next scene starts at end - t (inside this scene's silent tail)."""
    order = [i for i in sorted(durations) if durations[i] > 0]
    if not order:
        return []
    t = min(transition, min(durations[i] for i in order) / 3) if len(order) > 1 and transition > 0 else 0.0
    out, offset = [], 0.0
    for i in order:
        d = durations[i]
        out.append({"i": i, "start": round(offset, 3), "end": round(offset + d, 3), "dur": d, "t": t})
        offset += d - t
    return out


# ── which parts make a Short ───────────────────────────────────────────────────────────────────────────────────────
def _open_score(c: dict, first: bool) -> float:
    vo = str(c.get("voiceover") or "")
    s = STRONG_BEATS.get(str(c.get("beat") or "").lower(), 0)
    s += 2 if "?" in vo else 0
    s += 1 if CLIFF.search(vo) else 0
    s += 1 if str(c.get("emotion") or "").lower() in STRONG_EMOTIONS else 0
    s += 2 if first else 0          # the video's own hook was written to open
    return s


def _end_score(c: dict) -> float:
    vo = str(c.get("voiceover") or "")
    return (3 if "?" in vo or CLIFF.search(vo) else 0) + (2 if str(c.get("beat") or "").lower() in ("twist", "climax") else 0)


def windows(story: dict, tl: list, animated: set = frozenset()) -> list:
    """Every candidate Short: consecutive scenes, MIN_S..MAX_S seconds, ending on a finished sentence."""
    chunks = (story.get("script") or {}).get("chunks") or []
    cands = []
    for a in range(len(tl)):
        for b in range(a, len(tl)):
            start, end = tl[a]["start"] + (tl[a]["t"] if a else 0.0), tl[b]["end"] - tl[b]["t"]
            length = end - start
            if length > MAX_S:
                break
            if length < MIN_S:
                continue
            ca, cb = chunks[tl[a]["i"]], chunks[tl[b]["i"]]
            if not SENTENCE_END.search(str(cb.get("voiceover") or "").strip()):
                continue
            idx = [x["i"] for x in tl[a:b + 1]]
            score = (_open_score(ca, a == 0) * 1.5 + _end_score(cb)
                     + sum(1 for i in idx if str(chunks[i].get("beat") or "").lower() == "climax")
                     + 0.5 * sum(1 for i in idx if i in animated)
                     - abs(length - TARGET_S) / 10)
            cands.append({"scenes": idx, "start": round(start, 2), "end": round(end, 2), "length": round(length, 1),
                          "score": round(score, 2)})
    return cands


def choose(cands: list, k: int) -> list:
    """The k best windows that share no scene, in video order."""
    picked = []
    for c in sorted(cands, key=lambda c: (-c["score"], c["start"])):
        if len(picked) >= k:
            break
        if any(set(c["scenes"]) & set(p["scenes"]) for p in picked):
            continue
        picked.append(c)
    return sorted(picked, key=lambda c: c["start"])


# ── headline + title ───────────────────────────────────────────────────────────────────────────────────────────────
def _lang(story: dict) -> str:
    return str(story.get("language") or (story.get("script") or {}).get("language") or "hi").split("-")[0]


def fallback_copy(story: dict, w: dict) -> dict:
    chunks = story["script"]["chunks"]
    text = " ".join(str(chunks[i].get("voiceover") or "") for i in w["scenes"][:2])
    sentences = [x.strip(" \"“”'") for x in re.findall(r"[^।!?.…]+[।!?.…]*", text) if x.strip()]
    # a question first (it makes viewers stay), else the first sentence of 4+ words ("अरे!" alone says nothing)
    head = next((x for x in sentences if "?" in x and len(x.split()) >= 3), "") \
        or next((x for x in sentences if len(x.split()) >= 4), sentences[0] if sentences else "")
    words = head.split()
    head = " ".join(words[:8]) + ("…" if len(words) > 8 else "")
    title = (story.get("metadata") or {}).get("title") or story.get("title_hindi") or story.get("title_english") or ""
    return {"headline": head, "title": f"{head} | {title}"[:90]}


COPY_SYSTEM = ("You write YouTube Shorts packaging for an Indian storytelling channel. Never invent events that are not "
               "in the narration; no clickbait the clip does not deliver. Return JSON only.")


async def write_copy(story: dict, chosen: list) -> list:
    """Per Short: an on-screen hook headline (<= 7 words) and a YouTube title (<= 80 chars), in the narration's
    language. Local model first (CPU); a code fallback from the narration when it fails."""
    from services import llm
    chunks = story["script"]["chunks"]
    lang = _lang(story)
    clips = [{"short": n + 1, "narration": " ".join(str(chunks[i].get("voiceover") or "") for i in w["scenes"])[:900]}
             for n, w in enumerate(chosen)]
    prompt = (f"Story: {story.get('title_english') or story.get('title_hindi') or ''}\nLanguage: {lang}\n"
              f"Each Short below is a cut of the full video. For each write:\n"
              f"- headline: shown on screen for the whole Short, max 7 words, a question or a shocking/curious line that "
              f"makes a viewer stay; name the famous character when there is one\n"
              f"- title: YouTube title, max 80 characters, same language, curiosity without lying\n"
              f'Return {{"shorts": [{{"short": 1, "headline": "...", "title": "..."}}]}}\n\nSHORTS:\n'
              f"{json.dumps(clips, ensure_ascii=False)}")
    got = {}
    try:
        res = await llm.ask_json(COPY_SYSTEM, prompt, session="shorts-copy", retries=1, prefer_local=True,
                                 model=os.environ.get("OLLAMA_SCRIPT_MODEL", ""))
        for row in (res or {}).get("shorts") or []:
            if isinstance(row, dict) and isinstance(row.get("short"), int):
                got[row["short"] - 1] = row
    except Exception as e:
        print(f"[shorts-cut] copy model failed, using the narration: {str(e)[:160]}", flush=True)
    out = []
    for n, w in enumerate(chosen):
        fb = fallback_copy(story, w)
        row = got.get(n) or {}
        head = " ".join(str(row.get("headline") or "").split()[:9]) or fb["headline"]
        title = str(row.get("title") or "").strip()[:90] or fb["title"]
        out.append({"headline": head, "title": title})
    return out


# ── rendering ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _text_png(text: str, out: Path, box_h: int, size: int, colours, align_bottom: bool = False):
    from PIL import Image, ImageDraw
    from services import media
    img = Image.new("RGBA", (OUT_W, box_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    max_w = OUT_W - 90
    font, lines = media._thumb_lines(text, size, max_w)
    while size > 36 and (max(font.getlength(ln) for ln in lines) > max_w or len(lines) * size * 1.15 > box_h - 40):
        size = int(size * 0.92)
        font, lines = media._thumb_lines(text, size, max_w)
    lh = int(size * 1.15)
    y = (box_h - lh * len(lines)) - 30 if align_bottom else (box_h - lh * len(lines)) // 2
    stroke = max(4, size // 12)
    for k, ln in enumerate(lines):
        d.text((OUT_W // 2, y), ln, font=font, fill=colours[k % len(colours)], anchor="ma", stroke_width=stroke,
               stroke_fill=(0, 0, 0, 255))
        y += lh
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


async def render(final: Path, w: dict, headline: str, cta: str, out: Path) -> Path:
    from services import media
    tmp = out.with_suffix("")
    head_png = _text_png(headline, Path(f"{tmp}.head.png"), FG_Y, 82, [(255, 214, 10, 255), (255, 255, 255, 255)])
    cta_png = _text_png(cta, Path(f"{tmp}.cta.png"), OUT_H - FG_Y - FG_H, 52, [(255, 255, 255, 235)])
    length = w["end"] - w["start"]
    sw, sh = media._media_size(final)
    crop_w = min(sw, round(sh * 1240 / 1080))
    fc = (f"[0:v]split=2[bg][fg];"
          f"[bg]scale=-2:{OUT_H},crop={OUT_W}:{OUT_H},boxblur=28:2,eq=brightness=-0.22:saturation=0.9[bgb];"
          f"[fg]crop={crop_w}:{sh}:(iw-{crop_w})/2:0,scale={OUT_W}:{FG_H}[fgs];"
          f"[bgb][fgs]overlay=0:{FG_Y}[v1];[v1][1:v]overlay=0:0[v2];[v2][2:v]overlay=0:{FG_Y + FG_H},"
          f"fade=t=in:st=0:d=0.25,fade=t=out:st={max(0.0, length - 0.4):.2f}:d=0.4,setsar=1[v];"
          f"[0:a]afade=t=in:st=0:d=0.25,afade=t=out:st={max(0.0, length - 0.6):.2f}:d=0.6[a]")
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.stem + ".part.mp4")
    await media.run_ffmpeg("ffmpeg", "-y", "-ss", f"{w['start']:.3f}", "-t", f"{length:.3f}", "-i", str(final),
                           "-i", str(head_png), "-i", str(cta_png), "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
                           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-threads", "4", "-pix_fmt", "yuv420p",
                           "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-movflags", "+faststart", str(part))
    part.replace(out)
    for p in (head_png, cta_png):
        p.unlink(missing_ok=True)
    return out


def check(path: Path, want: float) -> list:
    """Problems with a rendered Short (empty = fine): vertical size, length, sound."""
    from services import media
    problems = []
    if not path.is_file():
        return ["file missing"]
    if media._media_size(path) != (OUT_W, OUT_H):
        problems.append(f"size {media._media_size(path)}")
    dur = media.ffprobe_duration(path)
    if abs(dur - want) > 1.0 or dur > 60:
        problems.append(f"length {dur:.1f}s (wanted {want:.1f}s, max 60)")
    if not media._has_audio_stream(path):
        problems.append("no sound")
    return problems


# ── the whole step ─────────────────────────────────────────────────────────────────────────────────────────────────
async def plan(story: dict) -> list:
    """The chosen windows for a story (no files written)."""
    from services import media, render_opts
    from services.limits import render_chunks
    import pipeline
    sid = story["_id"]
    final = MEDIA_ROOT / "final" / f"{sid}.mp4"
    durations = {}
    for i, c in enumerate(render_chunks(story)):
        p = MEDIA_ROOT / "clips" / sid / f"{i:02d}.mp4"
        if not c.get("excluded") and p.is_file():
            if p.stat().st_mtime > final.stat().st_mtime + 1:
                raise RuntimeError(f"scene {i + 1} was re-made after the final video — its timing is not the upload's")
            durations[i] = media.ffprobe_duration(p)
    channel = await db.channels.find_one({"_id": story.get("channel_id")}) or {}
    tl = timeline(story, durations, pipeline._transition(render_opts.resolve(story, channel)))
    if not tl or tl[-1]["end"] > media.ffprobe_duration(final) + 0.5:
        raise RuntimeError("scene clips do not add up to the final video — not cutting blind")
    animated = set((story.get("media") or {}).get("clip_plan") or [])
    return choose(windows(story, tl, animated), per_video())


async def make(story_id: str, setp=None) -> list:
    """Cut, check and record the Shorts of one uploaded video. Returns the records."""
    async def say(p, msg):
        if setp:
            await setp(p, msg)
    s = await db.stories.find_one({"_id": story_id})
    if not s:
        raise ValueError("story not found")
    final = MEDIA_ROOT / "final" / f"{story_id}.mp4"
    if not final.is_file():
        raise RuntimeError("no final video on disk")
    await say(10, "Finding the strongest moments")
    chosen = await plan(s)
    if not chosen:
        await db.stories.update_one({"_id": story_id}, {"$set": {"media.shorts_cut": [],
                                                                  "media.shorts_cut_note": "no 25-58 s part ends on a sentence"}})
        return []
    await say(25, f"Writing hooks for {len(chosen)} Shorts")
    copy = await write_copy(s, chosen)
    lang = _lang(s)
    records = []
    for n, (w, c) in enumerate(zip(chosen, copy)):
        await say(35 + 20 * n, f"Cutting Short {n + 1}/{len(chosen)}")
        out = MEDIA_ROOT / "shorts_cut" / story_id / f"{n + 1}.mp4"
        await render(final, w, c["headline"], CTA.get(lang, CTA["en"]), out)
        problems = check(out, w["end"] - w["start"])
        records.append({"n": n + 1, **w, **c, "file": f"/api/media/shorts_cut/{story_id}/{n + 1}.mp4",
                        "status": "failed" if problems else "ready", "problems": problems,
                        "made_at": utcnow().isoformat()})
    await db.stories.update_one({"_id": story_id}, {"$set": {"media.shorts_cut": records}})
    return records


# ── scheduling (called from the autopilot tick, every 20 min) ──────────────────────────────────────────────────────
async def _settings() -> dict:
    from services import daily_publish
    doc = (await db.settings.find_one({"key": "shorts_cut"})) or {}
    pub = await daily_publish.settings()
    # off until switched on (db.settings shorts_cut.enabled): the job handlers load only with an API restart, and the
    # autopilot tick that queues them runs the new code at once
    return {"enabled": bool(doc.get("enabled", False)), "auto_upload": doc.get("auto_upload", True),
            "per_day": int(doc.get("per_day", len(slots()))), "publisher_id": pub["publisher_id"],
            "channel_ids": pub["channel_ids"]}


async def _uploaded_videos(cfg: dict) -> list:
    q = {"media.approved_edition.kind": {"$ne": "short"}, "$or": [{"publish.youtube.video_id": {"$exists": True}},
                 {f"publish_by.{cfg['publisher_id']}.youtube.video_id": {"$exists": True}}]}
    if cfg["channel_ids"]:
        q["channel_id"] = {"$in": cfg["channel_ids"]}
    return [s async for s in db.stories.find(q, {"media.shorts_cut": 1, "publish": 1, "publish_by": 1, "mode": 1,
                                                 "media.aspect": 1})]


def current_slot(now: datetime, window_min: int = 45):
    """The start of the upload slot the clock is in, or None."""
    for hhmm in slots():
        h, m = (int(x) for x in hhmm.split(":"))
        start = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if start <= now < start + timedelta(minutes=window_min):
            return start
    return None


def _due_slot(now: datetime, done_today: int, window_min: int = 45, in_slot: int = 0) -> bool:
    """True when the clock is inside an upload slot that has not had its Short yet: ONE Short per slot (2026-11-21:
    the 20:30 slot uploaded two, at 20:30 and 20:50, because only the day's count was compared)."""
    start = current_slot(now, window_min)
    if start is None or in_slot:
        return False
    k = next(n for n, hhmm in enumerate(slots()) if hhmm == f"{start.hour:02d}:{start.minute:02d}")
    return done_today <= k


async def tick() -> dict:
    """Per channel (daily_publish.targets — each with its own publishing login): queue Short cutting for uploaded
    videos that have none, and the next upload when one of that channel's slots is due."""
    from job_queue import enqueue
    from services import daily_publish
    cfg = await _settings()
    if not cfg["enabled"]:
        return {"reason": "shorts disabled"}
    out = {}
    now = datetime.now(IST)
    t0 = now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    for t in await daily_publish.targets():
        pub = t["publisher_id"]
        videos = await _uploaded_videos({"publisher_id": pub, "channel_ids": t["channel_ids"]})
        todo = [s for s in videos if "shorts_cut" not in (s.get("media") or {}) and s.get("mode") != "stitch"
                and (s.get("media") or {}).get("aspect", "16:9") != "9:16"]
        if todo and "cut" not in out:  # one cut at a time overall (CPU, ~1-3 min a video); the newest upload first
            out["cut"] = await enqueue("cut_shorts", todo[-1]["_id"], "Shorts: cut from the uploaded video")
        if not cfg["auto_upload"] or not pub:
            continue
        done_today = await db.jobs.count_documents({"type": "publish_short", "created_at": {"$gte": t0},
                                                    "payload.publisher_id": pub,
                                                    "status": {"$in": ["queued", "running", "done"]}})
        slot = current_slot(now)
        in_slot = await db.jobs.count_documents({"type": "publish_short", "payload.publisher_id": pub,
                                                 "status": {"$in": ["queued", "running", "done"]},
                                                 "created_at": {"$gte": slot.astimezone(timezone.utc)}}) if slot else 0
        if done_today >= cfg["per_day"] or not _due_slot(now, done_today, in_slot=in_slot):
            continue
        nxt = next_short(videos)
        if nxt:
            sid, n = nxt
            out[f"upload:{pub}"] = await enqueue("publish_short", sid, f"Short {n} upload",
                                                 payload={"n": n, "publisher_id": pub})
    return out


def next_short(videos: list):
    """(story id, short n) to upload next: rotate across videos — the video with the fewest Shorts up goes first
    (newest upload breaks ties), its earliest ready Short."""
    best = None
    for k, s in enumerate(videos):
        rows = (s.get("media") or {}).get("shorts_cut") or []
        ready = [r for r in rows if r.get("status") == "ready"]
        if not ready:
            continue
        up = sum(1 for r in rows if r.get("status") == "uploaded")
        key = (up, -k)
        if best is None or key < best[0]:
            best = (key, s["_id"], ready[0]["n"])
    return (best[1], best[2]) if best else None


async def upload(story_id: str, n: int, publisher_id: str = "") -> dict:
    """Upload one ready Short (the job worker has bound the publishing account)."""
    from services import social
    s = await db.stories.find_one({"_id": story_id})
    rows = (s.get("media") or {}).get("shorts_cut") or []
    row = next((r for r in rows if r.get("n") == n), None)
    if not row or row.get("status") != "ready":
        raise RuntimeError(f"Short {n} is not ready ({(row or {}).get('status')})")
    path = MEDIA_ROOT / "shorts_cut" / story_id / f"{n}.mp4"
    problems = check(path, row["end"] - row["start"])
    if problems:
        raise RuntimeError("Short failed its check: " + "; ".join(problems))
    lang = _lang(s)
    long_id = long_video_id(s, publisher_id)
    meta = s.get("metadata") or {}
    tags = [t for t in (meta.get("hashtags") or []) if t][:12]
    desc = (f"{row['headline']}\n\n{LINK_LINE.get(lang, LINK_LINE['en'])}: https://youtu.be/{long_id}\n\n"
            if long_id else f"{row['headline']}\n\n") + " ".join(f"#{t}" for t in ["shorts", *tags[:8]])
    title = row["title"] if "#shorts" in row["title"].lower() else f"{row['title'][:88]} #shorts"
    channel = await db.channels.find_one({"_id": s.get("channel_id")}) or {}
    res = await asyncio.to_thread(social.yt_upload, path, title, desc, ["shorts", *tags],
                                  bool(channel.get("is_kids")), None, "public", True)
    await db.stories.update_one({"_id": story_id, "media.shorts_cut.n": n}, {"$set": {
        "media.shorts_cut.$.status": "uploaded", "media.shorts_cut.$.video_id": res.get("video_id"),
        "media.shorts_cut.$.url": res.get("url"), "media.shorts_cut.$.uploaded_at": utcnow().isoformat()}})
    return res
