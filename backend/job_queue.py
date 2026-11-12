import asyncio
import logging
import os
from datetime import datetime, timezone

from db import db

log = logging.getLogger("queue")

HEARTBEAT = {"last_beat": None, "active": 0, "workers": 0}
HANDLERS = {}
# repairs before new renders (2026-11-12): at priority 2 an auto_repair waited behind every queued produce and the rework
# sweeper never got a slot — a nearly finished video comes before a new one
PRIORITY = {"produce": 0, "publish": 0, "improve": -1, "auto_repair": -1, "script": 1, "script_segment": 1,
            "segment_fix": 1, "edit_request": 1,
            "ocr": 2, "segment": 2, "news": 3, "engagement": 3, "translate": 1, "variants": 1}
FAILURE_COLLECTION = {"ocr": "books", "segment": "books", "script": "stories",
                      "script_segment": "stories",
                      "produce": "stories", "segment_fix": "stories", "edit_request": "stories",
                      "translate": "stories"}
CANCELLED = set()          # job ids cancelled while running (same-process workers)
QUEUE_PAUSED = {"paused": False}


class JobCancelled(Exception):
    pass


def cancel_job(job_id):
    CANCELLED.add(str(job_id))


def is_cancelled(job_id):
    return str(job_id) in CANCELLED


def now():
    return datetime.now(timezone.utc)


def register(job_type: str, handler):
    HANDLERS[job_type] = handler


async def enqueue(job_type: str, ref_id: str, label: str = "", payload=None):
    from models import Job

    # never stack duplicate system jobs
    if job_type in ("news", "engagement"):
        active = await db.jobs.count_documents(
            {"type": job_type, "ref_id": "system", "status": {"$in": ["queued", "running"]}})
        if active:
            return None
    # one active job per (type, ref) — re-enqueue is a no-op while one is queued/running
    active = await db.jobs.count_documents(
        {"type": job_type, "ref_id": ref_id, "status": {"$in": ["queued", "running"]}})
    if active:
        return None
    job = Job(type=job_type, ref_id=ref_id, label=label, payload=payload or {},
              priority=PRIORITY.get(job_type, 2))
    await db.jobs.insert_one(job.to_mongo())
    return job.id


async def _update(job_id, **kw):
    await db.jobs.update_one({"_id": job_id}, {"$set": kw})


# owner 2026-10-23: production stopped until the pipeline is calibrated. A lock in db.settings ("production_lock")
# keeps every generation job queued — an earlier session resumed production by re-enabling the autopilot and
# re-queuing jobs; flags on stories and the autopilot alone could not prevent that.
GENERATION_JOBS = ["produce", "prepare", "script", "script_segment", "segment_fix", "edit_request", "improve", "auto_repair",
                   "variants", "translate"]


async def production_locked() -> dict:
    doc = await db.settings.find_one({"key": "production_lock"}) or {}
    return doc if doc.get("locked") else {}


# owner 2026-10-25: "activate all background services, let them run parallelly as second priority to calibration".
# production_lock.background = True: calibration (the allow-listed stories) keeps absolute priority; background work
# (autopilot videos, asset library) renders only while NO calibration job is queued or running — one render at a time.
# Script writing (CPU / Gemini, no GPU) may run alongside.
BACKGROUND_PARALLEL = ["script", "script_segment"]


async def calibration_pending(lock: dict = None) -> bool:
    """A calibration story holds background work only while it has work queued or running. 2026-10-25: Savitri's
    improve job failed and left the story "rendering" with no job — a story status that nothing could advance held the
    autopilot render (and the asset library) for 5.5 h with the GPU idle, until the 6 h orphan sweep."""
    lock = lock if lock is not None else await production_locked()
    allow = list((lock or {}).get("allow") or [])
    return bool(allow) and await db.jobs.count_documents({"ref_id": {"$in": allow}, "type": {"$in": GENERATION_JOBS},
                                                          "status": {"$in": ["queued", "running"]}}) > 0


async def background_allowed() -> bool:
    """Background services may act: production unlocked, or locked in background mode (calibration first)."""
    lock = await production_locked()
    return not lock or bool(lock.get("background"))


RENDER_JOBS = ["produce", "auto_repair", "improve", "restage"]
RENDER_SLOTS = int(os.environ.get("RENDER_SLOTS", "2"))
_CLAIM_LOCK = asyncio.Lock()


async def _claim_next(idx: int):
    query = {"status": "queued"}
    # RENDER_SLOTS renders at a time (owner 2026-11-12: "do not keep gpu on hold ever" — was one, and a render's CPU
    # phases (script checks, narration, stitching, the final gate, a voice-only repair) held the only slot while the GPU
    # stood idle). Every GPU user — stills, clips, repairs, asset portraits, vision QC — takes studio_local's one GPU
    # lock, so two renders never draw at the same moment; one draws while the other works on the CPU. Never two
    # renders of the same story.
    running = [j["ref_id"] async for j in db.jobs.find({"type": {"$in": RENDER_JOBS}, "status": "running"}, {"ref_id": 1})]
    if len(running) >= RENDER_SLOTS:
        query["type"] = {"$nin": RENDER_JOBS}
    elif running:
        query["$nor"] = [{"type": {"$in": RENDER_JOBS}, "ref_id": {"$in": running}}]
    lock = await production_locked()
    if lock:
        # an owner-approved acceptance render may pass the lock (production_lock.allow = [story ids])
        allowed = [{"type": {"$nin": GENERATION_JOBS}}, {"ref_id": {"$in": list(lock.get("allow") or [])}}]
        if lock.get("background"):
            if await calibration_pending(lock):
                allowed.append({"type": {"$in": BACKGROUND_PARALLEL}})  # scripts only: no GPU while calibrating
            else:
                allowed = None  # calibration finished: background renders run (one at a time via the autopilot)
        if allowed:
            query["$or"] = allowed
    return await db.jobs.find_one_and_update(
        query,
        {"$set": {"status": "running", "started_at": now(), "worker": f"worker-{idx}"}},
        sort=[("priority", 1), ("created_at", 1)],
    )


async def _settle_tokens(job, ok: bool, reason: str = ""):
    """Consume the video's reserved tokens on success, refund them otherwise."""
    reservation_id = (job.get("payload") or {}).get("reservation_id")
    if not reservation_id:
        return
    import credits
    try:
        if ok:
            await credits.consume_reservation(reservation_id, job.get("_id", ""))
        else:
            await credits.release_reservation(reservation_id, reason)
    except Exception as e:
        log.error("token settlement for job %s failed: %s", job["_id"], e)


async def _execute_job(job, idx):
    """Run one claimed job to completion and record its terminal status."""
    job_id = job["_id"]
    from services.generation import generation_context, record_event, redact
    from services import keys as _keys

    # ── Set generation context (story_id, job_id) ─────────────────────────
    context_token = generation_context.set({'story_id': job.get('ref_id', ''), 'job_id': job_id,
                                            'job_type': job.get('type', '')})  # LLM slot priority (services/llm.py)

    # ── Load per-owner keys into async context ────────────────────────────
    owner_id = ""
    ref = job.get("ref_id") or ""
    if ref and ref != "system":
        story = await db.stories.find_one({"_id": ref}, {"owner_id": 1})
        if not story:
            book = await db.books.find_one({"_id": ref}, {"owner_id": 1})
            story = book
        owner_id = (story or {}).get("owner_id", "")
    if not owner_id:
        owner_id = await _keys.system_owner_id()
    owner_vals = await _keys.load_for_owner(owner_id)
    keys_token = _keys.set_active(owner_vals)
    # Publishing / replies act on the story owner's own channel & account.
    from services import social as _social, social_accounts as _social_accounts
    # a shared video is published to the PUBLISHER's own channel, never the admin owner's (owner 2026-10-25)
    social_token = await _social_accounts.bind_owner((job.get("payload") or {}).get("publisher_id") or owner_id)

    try:
        HEARTBEAT["active"] += 1
        HEARTBEAT["last_beat"] = now()
        handler = HANDLERS.get(job["type"])
        if not handler:
            raise RuntimeError(f"no handler for job type {job['type']}")

        async def setp(progress, stage, jid=job_id):
            # heartbeat_at lets the health check tell a slow job from a stuck one
            fields = {"stage": stage, "heartbeat_at": now()}
            if progress is not None:
                fields["progress"] = int(progress)
            await _update(jid, **fields)

        await handler(job, setp)
        await _update(job_id, status="done", progress=100, stage="complete", finished_at=now())
        await _settle_tokens(job, True)
    except JobCancelled:
        print(f"[queue] job {job_id} cancelled by user", flush=True)
        await _update(job_id, status="cancelled", stage="stopped by user", finished_at=now())
        await _settle_tokens(job, False, "stopped by user")
        if job.get("ref_id") and job["ref_id"] != "system":
            await db.stories.update_one(
                {"_id": job["ref_id"], "status": "rendering"},
                {"$set": {"status": "script_ready", "stage": "Stopped by user", "error": ""}})
    except Exception as e:
        message = redact(e) or f'{type(e).__name__}: no provider details were returned'
        log.error("job %s failed: %s", job_id, message)
        await record_event(job['type'], 'pipeline', 'failed', error=e, segment=(job.get('payload') or {}).get('index'))
        await _update(job_id, status="failed", error=message, finished_at=now())
        await _settle_tokens(job, False, "video render failed")
        coll = FAILURE_COLLECTION.get(job["type"])
        if coll and job.get("ref_id") and job["ref_id"] != "system":
            await db[coll].update_one(
                {"_id": job["ref_id"]},
                {"$set": {"status": "failed", "error": message}},
            )
        elif job.get("ref_id") and job["ref_id"] != "system":
            # improve / auto_repair / recompile put the story in "rendering"; a failure must not leave it there with no
            # job behind it (2026-10-25: a failed improve held the calibration lock until the 6 h orphan sweep)
            await db.stories.update_one(
                {"_id": job["ref_id"], "status": "rendering"},
                {"$set": {"status": "failed", "stage": f"{job['type']} failed: {message[:160]}", "error": message}})
    finally:
        if job["type"] in RENDER_JOBS + ["segment_fix", "restage"] and job.get("ref_id"):
            try:  # no picture is drawn for a render that is over (2026-11-11: Indra's leftovers blocked Pramati)
                from services import studio_local
                studio_local.stop_story_launches(job["ref_id"])
            except Exception as e:
                log.warning(f"stopping leftover redraws failed: {e}")
        generation_context.reset(context_token)
        _keys.reset(keys_token)
        _social.unbind(social_token)
        HEARTBEAT["active"] = max(0, HEARTBEAT["active"] - 1)
        HEARTBEAT["last_beat"] = now()


async def _worker(idx: int):
    while True:
        if QUEUE_PAUSED["paused"]:
            HEARTBEAT["active"] = 0
            await asyncio.sleep(2)
            continue
        async with _CLAIM_LOCK:  # the one-render check and the claim must not interleave across workers
            job = await _claim_next(idx)
        if not job:
            HEARTBEAT["active"] = 0
            await asyncio.sleep(1.5)
            continue
        await _execute_job(job, idx)


async def recover():
    async for j in db.jobs.find({"status": "running"}):
        await _update(j["_id"], status="queued", stage="recovered")


def default_worker_count() -> int:
    """No hard cap — configurable via JOB_WORKERS. Defaults to a fraction of cores,
    since most job work is I/O/subprocess-bound (Ollama HTTP calls, ffmpeg, the
    Studio subprocess) rather than CPU-bound in this process."""
    env = os.environ.get("JOB_WORKERS", "").strip()
    if env:
        return max(1, int(env))
    return max(2, min(16, (os.cpu_count() or 4)))


async def start_workers(n=None):
    if n is None:
        n = default_worker_count()
    await recover()
    for i in range(n):
        asyncio.create_task(_worker(i))
    HEARTBEAT["workers"] = n
    HEARTBEAT["last_beat"] = now()
    print(f"[queue] started {n} workers (JOB_WORKERS={os.environ.get('JOB_WORKERS', 'unset')})", flush=True)
