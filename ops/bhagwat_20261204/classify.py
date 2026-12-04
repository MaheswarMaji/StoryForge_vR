"""One-off (owner 2026-12-04): go through every story extracted from the Shrimad Bhagwat and decide, for each, whether
its WHOLE story can be told as a Short (9:16, at most 3 min) or needs a video (16:9, at most 10 min), or is a teaching
passage with no story. Gemini Flash, ~20 stories per call. Writes story.bhagwat_plan only; resumable (skips planned)."""
import asyncio
import json
import sys
from datetime import datetime, timezone

sys.path.insert(0, "/home/siddhesh/apps/storyforge/backend")
import dotenv  # noqa: E402
dotenv.load_dotenv("/home/siddhesh/apps/storyforge/backend/.env")
from db import db  # noqa: E402
from services import gemini  # noqa: E402

BOOK = "6b09e840e63fc60ea3b7c996"
BATCH = 20
SYSTEM = (
    "You plan a Hindi YouTube channel that retells the Shrimad Bhagavata Mahapurana (Gita Press). Narration is Hindi at "
    "a brisk storytelling pace: about 160 Hindi words per minute. Every piece must tell its episode COMPLETELY — "
    "beginning, turning point and ending, nothing left as a teaser. A SHORT is vertical, at most 180 seconds "
    "(~480 words). A VIDEO is horizontal, 240-600 seconds (~640-1600 words). Choose SHORT only when the whole episode, "
    "with its key events and its ending, fits in 180 s without becoming a bare summary; otherwise VIDEO with the "
    "seconds it really needs (never above 600: if more is needed, 600 and say which parts to compress). Mark a passage "
    "TEACHING when it is mainly hymn, praise, philosophy, cosmology or instruction with no real narrative events. "
    "Return ONLY JSON.")


def card(s):
    src = (s.get("source_text") or "").strip()
    chars = [c.get("name") for c in s.get("characters") or [] if isinstance(c, dict)][:8]
    return {"id": s["_id"], "title": s.get("title_hindi") or s.get("title_english"), "title_en": s.get("title_english"),
            "source": s.get("source"), "pages": [s.get("page_start"), s.get("page_end")], "source_chars": len(src),
            "characters": chars, "setting": s.get("setting"), "conflict": s.get("conflict"), "twist": s.get("twist"),
            "climax": s.get("climax"), "resolution": s.get("resolution"),
            "opening_text": src[:700], "closing_text": src[-500:]}


async def main():
    q = {"book_id": BOOK, "bhagwat_plan": {"$exists": False}, "status": {"$ne": "archived"}}
    rows = [s async for s in db.stories.find(q).sort([("page_start", 1), ("created_at", 1)])]
    print(f"{len(rows)} stories to plan", flush=True)
    for i in range(0, len(rows), BATCH):
        part = rows[i:i + BATCH]
        prompt = ("For each story below return {\"plans\": [{\"id\", \"kind\": \"story|teaching\", \"format\": "
                  "\"short|video\", \"seconds\": <int>, \"key_events\": [3-8 short English phrases, in order, "
                  "through the ending], \"reason\": <one short English sentence>}]} — one entry per id, same order.\n\n"
                  + json.dumps([card(s) for s in part], ensure_ascii=False))
        for attempt in range(3):
            try:
                out = await gemini.chat_json(SYSTEM, prompt, session="book-plan", retries=1)
                break
            except Exception as e:
                print(f"batch {i // BATCH + 1}: {str(e)[:200]}", flush=True)
                if "quota" in str(e).lower() or attempt == 2:
                    return
                await asyncio.sleep(30)
        plans = {p.get("id"): p for p in (out or {}).get("plans") or [] if isinstance(p, dict)}
        n = 0
        for s in part:
            p = plans.get(s["_id"])
            if not p:
                continue
            kind = "teaching" if p.get("kind") == "teaching" else "story"
            fmt = "short" if p.get("format") == "short" else "video"
            sec = int(p.get("seconds") or (150 if fmt == "short" else 420))
            sec = max(60, min(180, sec)) if fmt == "short" else max(240, min(600, sec))
            await db.stories.update_one({"_id": s["_id"]}, {"$set": {"bhagwat_plan": {
                "kind": kind, "format": fmt, "seconds": sec, "key_events": [str(x)[:120] for x in p.get("key_events") or []][:8],
                "reason": str(p.get("reason") or "")[:300], "model": "gemini", "at": datetime.now(timezone.utc)}}})
            n += 1
        print(f"batch {i // BATCH + 1}/{-(-len(rows) // BATCH)}: {n}/{len(part)} planned", flush=True)
        await asyncio.sleep(8)


asyncio.run(main())
