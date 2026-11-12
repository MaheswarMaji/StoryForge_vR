"""Daily upload (owner 2026-10-26: "as now the channel is live, we have to upload one video daily"; chosen mode: the
owner approves every video, approved videos upload automatically — one a day at 07:00 IST, oldest approval first).

tick() (timer storyforge-publish, 07:00 IST): the oldest approved, rendered video of the live channel that is not yet on
it → the normal publish job, on the account that owns the channel (db.settings daily_publish.publisher_id). It waits for
the job and reports the link or the error on Telegram; with nothing approved it lists the videos waiting for review.
At most per_day uploads a day, and a video already on the channel is never uploaded again (2026-10-25: Garuda went up
twice from two clicks). Settings: db.settings key "daily_publish".
"""
import os
import asyncio
from datetime import datetime, timedelta, timezone

from db import db

IST = timezone(timedelta(hours=5, minutes=30))
# the timer's time (owner 2026-11-12: 18:30 IST for two weeks, until 26 Nov — the channel's best video went up on an
# evening; the channel playbook compares both times afterwards). Keep in step with storyforge-publish.timer.
UPLOAD_TIME = os.environ.get("DAILY_UPLOAD_TIME", "18:30")
DEFAULTS = {"enabled": True, "platform": "youtube", "publisher_id": "", "channel_ids": [], "per_day": 1}
LABEL = "Daily upload"


def _tg(text: str):
    try:
        import health
        health.telegram(text)
    except Exception:
        pass


async def settings() -> dict:
    doc = (await db.settings.find_one({"key": "daily_publish"})) or {}
    return {**DEFAULTS, **{k: v for k, v in doc.items() if k in DEFAULTS}}


def published(s: dict, publisher: str, platform: str, exact: bool = False) -> bool:
    """On that account (publish_by) — or, unless exact, through the owner's own publish too (the queue stays safe)."""
    on_account = ((s.get("publish_by") or {}).get(publisher) or {}).get(platform) if publisher else None
    own = (s.get("publish") or {}).get(platform)
    return bool(on_account or (own if not exact or not publisher else None))


def _title(s: dict) -> str:
    return (s.get("metadata") or {}).get("title") or s.get("title_english") or s.get("title_hindi") or s["_id"]


async def queue(cfg: dict = None) -> list:
    """Approved, rendered videos of the live channel not yet uploaded, oldest approval first."""
    cfg = cfg or await settings()
    q = {"status": "approved", "media.final": {"$exists": True, "$ne": ""}}
    if cfg["channel_ids"]:
        q["channel_id"] = {"$in": cfg["channel_ids"]}
    rows = [s async for s in db.stories.find(q, {"title_english": 1, "title_hindi": 1, "metadata.title": 1, "publish": 1,
                                                 "publish_by": 1, "approved_at": 1, "updated_at": 1})]
    rows = [s for s in rows if not published(s, cfg["publisher_id"], cfg["platform"])]
    return sorted(rows, key=lambda s: s.get("approved_at") or s.get("updated_at") or datetime.min)


async def _uploads_today(cfg: dict) -> int:
    t0 = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    return await db.jobs.count_documents({"type": "publish", "label": {"$regex": f"^{LABEL}"}, "created_at": {"$gte": t0},
                                          "status": {"$in": ["queued", "running", "done"]}})


async def tick(wait_min: int = 45) -> dict:
    from job_queue import enqueue
    cfg = await settings()
    if not cfg["enabled"]:
        return {"reason": "daily upload disabled"}
    if not cfg["publisher_id"]:
        _tg("⚠️ Daily upload: no publishing account set (daily_publish.publisher_id) — nothing uploaded.")
        return {"reason": "no publisher_id"}
    if await _uploads_today(cfg) >= cfg["per_day"]:
        return {"reason": "already uploaded today"}
    q = await queue(cfg)
    base = "https://storyforge.driftquant.com/stories/"
    if not q:
        waiting = [s async for s in db.stories.find({"status": "in_review", "media.quality.ok": True,
                                                     **({"channel_id": {"$in": cfg["channel_ids"]}} if cfg["channel_ids"] else {})},
                                                    {"title_english": 1, "title_hindi": 1, "metadata.title": 1}).sort("updated_at", -1).limit(5)]
        _tg(f"📭 Daily upload ({UPLOAD_TIME}): no approved video is waiting, so nothing went up today."
            + ("\nReady for your review:\n" + "\n".join(f"• {_title(s)}\n  {base}{s['_id']}" for s in waiting)
               if waiting else "\nNo finished video is waiting for review either."))
        return {"reason": "nothing approved", "awaiting_review": len(waiting)}
    s = q[0]
    job_id = await enqueue("publish", s["_id"], f"{LABEL}: {_title(s)}"[:120],
                           payload={"platform": cfg["platform"], "publisher_id": cfg["publisher_id"]})
    for _ in range(wait_min * 4):
        await asyncio.sleep(15)
        j = await db.jobs.find_one({"_id": job_id}, {"status": 1, "error": 1})
        if j and j.get("status") in ("done", "failed", "cancelled"):
            break
    j = await db.jobs.find_one({"_id": job_id}, {"status": 1, "error": 1}) or {}
    after = await db.stories.find_one({"_id": s["_id"]}, {"publish_by": 1, "publish": 1}) or {}
    res = ((after.get("publish_by") or {}).get(cfg["publisher_id"]) or {}).get(cfg["platform"]) \
        or (after.get("publish") or {}).get(cfg["platform"]) or {}
    if j.get("status") == "done" and res:
        _tg(f"📢 Daily upload done: {_title(s)}\n{res.get('url') or res.get('video_id')}\n"
            f"{len(q) - 1} more approved video(s) in the upload queue.")
    else:
        _tg(f"❌ Daily upload failed: {_title(s)} — {j.get('status') or 'no result'}: {str(j.get('error') or '')[:200]}\n"
            f"{base}{s['_id']}")
    return {"story": s["_id"], "job": job_id, "status": j.get("status"), "result": res, "queue_left": len(q) - 1}


async def summary_line() -> str:
    """For the evening Telegram summary: what tomorrow's 07:00 upload will be."""
    cfg = await settings()
    if not cfg["enabled"]:
        return "📢 Daily upload is off."
    q = await queue(cfg)
    review = await db.stories.count_documents({"status": "in_review", "media.quality.ok": True,
                                               **({"channel_id": {"$in": cfg["channel_ids"]}} if cfg["channel_ids"] else {})})
    nxt = f"next upload {UPLOAD_TIME}: {_title(q[0])}" if q else f"nothing approved for the next {UPLOAD_TIME} upload"
    return f"📢 Upload queue: {len(q)} approved ({nxt}); {review} passed video(s) waiting for your review."
