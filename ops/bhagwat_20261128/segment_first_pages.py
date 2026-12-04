"""One-off (owner 2026-11-28): put the new OCR text of bhagwat-puran.pdf on its book record and extract stories from
pages 1..LAST with the new whole-book story detection, outside the live API (which still runs the old code until a
restart). No scripts are queued (the old API code would write them without the source identity). Resumable: running
it again continues from the last finished part (books.segment)."""
import asyncio
import json
import sys
import time

sys.path.insert(0, "/home/siddhesh/apps/storyforge/backend")
import tasks  # noqa: E402
from db import db  # noqa: E402
from services import ocr  # noqa: E402

BOOK = "6b09e840e63fc60ea3b7c996"
PAGES = sys.argv[1]
LAST = int(sys.argv[2]) if len(sys.argv) > 2 else 200


class _Books:
    """db.books, but the segment job sees only pages 1..LAST."""
    async def find_one(self, q, *a, **k):
        b = await db.books.find_one(q, *a, **k)
        if b and b.get("_id") == BOOK:
            b["pages"] = [p for p in b.get("pages") or [] if p.get("page", 0) <= LAST]
        return b

    def __getattr__(self, name):
        return getattr(db.books, name)


class _DB:
    books = _Books()

    def __getattr__(self, name):
        return getattr(db, name)


RENDER_JOBS = ["produce", "auto_repair", "restage", "recover", "improve"]


def _yield_to_renders():
    """2026-12-04: this process calls the shared CPU Ollama outside the API's priority slot, so its llama3.1:8b ran next
    to the renders' gemma3:27b fact checks (load 152 on 64 cores; one check took 57 min for 73 tokens) and the renders
    were set aside as stalled. Each LLM call now waits while any render job runs."""
    from services import llm
    orig = llm._PrioritySlot.acquire

    async def acquire(self, priority):
        waited = 0
        while await db.jobs.count_documents({"type": {"$in": RENDER_JOBS}, "status": "running"}, limit=1):
            if waited % 30 == 0:
                print(f"[bhagwat-seg] waiting: a render is running ({waited} min)", flush=True)
            await asyncio.sleep(60)
            waited += 1
        return await orig(self, priority)

    llm._PrioritySlot.acquire = acquire


async def main():
    _yield_to_renders()
    book = await db.books.find_one({"_id": BOOK}, {"pages": 0})
    if not (book.get("segment") or {}).get("windows"):  # first run: store the OCR text
        pages = json.load(open(PAGES))
        langs = sorted({p["language"] for p in pages if p["text"].strip()})
        await db.books.update_one({"_id": BOOK}, {"$set": {
            "pages": pages, "total_pages": len(pages), "languages": langs, "error": "",
            "structured": {"source_file": book["filename"], "language": ",".join(langs), "total_pages": len(pages),
                           "chapters": ocr.build_chapters(pages)}}})
        print(f"[bhagwat-seg] stored OCR of {len(pages)} pages on {BOOK}", flush=True)
    await db.books.update_one({"_id": BOOK}, {"$set": {"status": "segmenting", "progress": 5}})

    tasks.db = _DB()
    tasks.SEGMENT_AUTO_SCRIPT = 0
    tasks.SEGMENT_MAX_STORIES = 3000  # the whole Puran: every story, not the default 500 per book
    t0 = time.time()

    async def setp(progress, stage):
        print(f"[bhagwat-seg] {int(time.time() - t0) // 60} min · {stage}", flush=True)
        upd = {"stage": stage}
        if progress is not None:
            upd["progress"] = int(progress)
        await db.books.update_one({"_id": BOOK}, {"$set": upd})

    try:
        await tasks.run_segment_job({"ref_id": BOOK}, setp)
    except Exception as e:
        await db.books.update_one({"_id": BOOK}, {"$set": {"status": "failed", "error": str(e)[:300]}})
        raise
    n = await db.stories.count_documents({"book_id": BOOK})
    await db.books.update_one({"_id": BOOK}, {"$set": {"stage": f"Pages 1–{LAST} read: {n} stories"}})
    print(f"[bhagwat-seg] finished in {int(time.time() - t0) // 60} min — {n} stories", flush=True)


asyncio.run(main())
