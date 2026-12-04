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
PRIORITY = {"recover": -2, "produce": 0, "publish": 0, "improve": -1, "auto_repair": -1, "script": 1, "script_segment": 1,
            "segment_fix": 1, "edit_request": 1,
            "audit_recheck": 0, "ocr": 2, "segment": 2, "cut_shorts": 2, "subtitles": 2, "publish_short": 0, "news": 3, "engagement": 3, "translate": 1, "variants": 1}
FAILURE_COLLECTION = {"ocr": "books", "segment": "books", "script": "stories",
                      "script_segment": "stories",
                      "produce": "stories", "segment_fix": "stories", "edit_request": "stories",
                      "translate": "stories"}
CANCELLED = set()          # job ids cancelled while running (same-process workers)
# job id -> its handler task in this process, and why another process (health.py self-heal) took it back: the status it
# wrote ("queued" = re-run it, "cancelled" = set aside). The self-heal used to restart the whole API for one stalled
# render, killing every other running job each time (18 restarts 2026-11-29..12-03).
_RUNNING_TASKS = {}
_EXTERNAL_STOP = {}
QUEUE_PAUSED = {"paused": False}


class JobCancelled(Exception):
    pass


# Owner 2026-11-28: "Once a story approved for upload, no need to work on that as that is already published." No job that
# rewrites, re-renders, repairs or re-checks a story runs once it is approved or published (the Yayati video kept being
# worked on after approval). Publishing-side jobs (publish, Shorts cuts, subtitles, variants, translations) still run.
STORY_WORK_JOBS = {"script", "script_segment", "produce", "prepare", "segment_fix", "recompile", "edit_request", "improve",
                   "auto_repair", "recover", "audit_recheck", "restage"}
FINAL_STATUSES = ("approved", "published")


async def story_is_final(job_type: str, ref_id: str) -> bool:
    """True when job_type would work on a story that is already approved / published."""
    if job_type not in STORY_WORK_JOBS or not ref_id or ref_id == "system":
        return False
    s = await db.stories.find_one({"_id": ref_id}, {"status": 1})
    return bool(s) and s.get("status") in FINAL_STATUSES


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
    if await story_is_final(job_type, ref_id):
        print(f"[queue] {job_type} for {ref_id} refused: the story is approved / published (no further work)", flush=True)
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
GENERATION_JOBS = ["audit_recheck", "recover", "recompile", "restage", "produce", "prepare", "script", "script_segment", "segment_fix", "edit_request", "improve", "auto_repair",
                   "variants", "translate"]


async def production_locked() -> dict:
    doc = await db.settings.find_one({"key": "production_lock"}) or {}
    return doc if doc.get("locked") else {}


# owner 2026-10-25: "activate all background services, let them run parallelly as second priority to calibration".
# production_lock.background = True: calibration (the allow-listed stories) keeps absolute priority; background work
# (autopilot videos, asset library) renders only while NO calibration job is queued or running — one render at a time.
# Script writing (CPU / Gemini, no GPU) may run alongside.
BACKGROUND_PARALLEL = ["script", "script_segment", "audit_recheck"]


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


RENDER_JOBS = ["recover", "produce", "auto_repair", "improve", "restage", "segment_fix", "recompile", "edit_request"]
RENDER_SLOTS = int(os.environ.get("RENDER_SLOTS", "2"))
# Repairs and new renders share the Studio GPU lock but can overlap their network and CPU work.
REPAIR_SLOTS = max(1, int(os.environ.get("REPAIR_SLOTS", "2")))
AUDIT_SLOTS = max(1, int(os.environ.get("AUDIT_SLOTS", "2")))
REPAIR_RENDER_JOBS = [kind for kind in RENDER_JOBS if kind != "produce"]
_CLAIM_LOCK = asyncio.Lock()


async def render_hours_by_channel(days: int = 7) -> dict:
    """{channel id: hours} of render jobs (draw + animate + repair) that ran in the last `days` days."""
    from datetime import timedelta
    since = now() - timedelta(days=days)
    rows = [j async for j in db.jobs.find({"type": {"$in": RENDER_JOBS}, "started_at": {"$gte": since}},
                                          {"ref_id": 1, "started_at": 1, "finished_at": 1, "status": 1})]
    chans = {s["_id"]: s.get("channel_id") async for s in
             db.stories.find({"_id": {"$in": list({j["ref_id"] for j in rows})}}, {"channel_id": 1})}
    out = {}
    for j in rows:
        end = j.get("finished_at") or (now() if j.get("status") == "running" else j["started_at"])
        a, b = j["started_at"], end
        a = a if a.tzinfo else a.replace(tzinfo=timezone.utc)
        b = b if b.tzinfo else b.replace(tzinfo=timezone.utc)
        c = chans.get(j["ref_id"])
        out[c] = out.get(c, 0.0) + max(0.0, (b - a).total_seconds() / 3600)
    return out


async def _fair_share() -> dict | None:
    """GPU split between channels (owner 2026-11-21: "GPU split half half almost between two channels"): when queued
    new videos (produce) belong to several channels of db.settings gpu_share.shares {channel id: weight}, only the
    channel furthest below its share over the last 7 days may start one. Repairs are never held back."""
    cfg = await db.settings.find_one({"key": "gpu_share"}) or {}
    shares = {k: float(v) for k, v in (cfg.get("shares") or {}).items() if float(v) > 0}
    if len(shares) < 2:
        return None
    queued = [j["ref_id"] async for j in db.jobs.find({"status": "queued", "type": "produce"}, {"ref_id": 1})]
    if not queued:
        return None
    story_ch = {s["_id"]: s.get("channel_id") async for s in
                db.stories.find({"_id": {"$in": queued}}, {"channel_id": 1})}
    chans = {c for c in story_ch.values() if c in shares}
    if len(chans) < 2:
        return None
    used = await render_hours_by_channel()
    best = min(chans, key=lambda c: (used.get(c, 0.0) / shares[c], c))
    others = [sid for sid, c in story_ch.items() if c != best]
    return {"type": "produce", "ref_id": {"$in": others}}


async def _claim_next(idx: int):
    query = {"status": "queued"}
    if _RUNNING_TASKS:  # a job taken back by the self-heal is claimed again only once its old run here has ended
        query["_id"] = {"$nin": list(_RUNNING_TASKS)}
    running = [j async for j in db.jobs.find({"status": "running"}, {"_id": 0, "ref_id": 1, "type": 1})]
    busy_stories = [j["ref_id"] for j in running if j.get("ref_id") and j["ref_id"] != "system"]
    blocked = []
    if sum(j["type"] == "produce" for j in running) >= RENDER_SLOTS:
        blocked.append("produce")
    if sum(j["type"] in REPAIR_RENDER_JOBS for j in running) >= REPAIR_SLOTS:
        blocked.extend(REPAIR_RENDER_JOBS)
    if sum(j["type"] == "audit_recheck" for j in running) >= AUDIT_SLOTS:
        blocked.append("audit_recheck")
    if blocked:
        query["type"] = {"$nin": blocked}
    if busy_stories:
        query["$nor"] = [{"ref_id": {"$in": busy_stories}}]
    try:
        held = await _fair_share()
        if held:
            query.setdefault("$nor", []).append(held)
    except Exception as e:  # the split must never stop the queue
        log.error("gpu share check failed: %s", e)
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
    from services.story_lock import mutation_lock, StoryBusy
    if job.get("ref_id") and job["ref_id"] != "system":
        try:
            with mutation_lock(job["ref_id"]):
                return await _execute_job_locked(job, idx)
        except StoryBusy:
            await _update(job["_id"], status="queued", stage="Waiting for this video's current operation")
            await asyncio.sleep(1.5)
            return
    return await _execute_job_locked(job, idx)


async def _execute_job_locked(job, idx):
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
        if await story_is_final(job["type"], ref):  # approved after this job was queued
            print(f"[queue] job {job_id} ({job['type']}) skipped: story {ref} is approved / published", flush=True)
            await _update(job_id, status="cancelled", stage="skipped: the story is approved / published",
                          finished_at=now())
            await _settle_tokens(job, False, "story already approved")
            return

        async def setp(progress, stage, jid=job_id):
            # heartbeat_at lets the health check tell a slow job from a stuck one
            fields = {"stage": stage, "heartbeat_at": now()}
            if progress is not None:
                fields["progress"] = int(progress)
            await _update(jid, **fields)

        task = asyncio.ensure_future(handler(job, setp))
        _RUNNING_TASKS[job_id] = task
        try:
            await task
        except asyncio.CancelledError:
            if task.cancelled() and job_id in _EXTERNAL_STOP:
                raise JobCancelled()
            raise
        finally:
            _RUNNING_TASKS.pop(job_id, None)
        await _update(job_id, status="done", progress=100, stage="complete", finished_at=now())
        await _settle_tokens(job, True)
    except JobCancelled:
        external = _EXTERNAL_STOP.pop(job_id, None)
        if external:
            CANCELLED.discard(str(job_id))  # the re-queued run must not see the old stop
        if external == "queued":
            print(f"[queue] job {job_id} stopped here: re-queued by the self-heal", flush=True)
            return  # the job document is queued again — it runs afresh (cached stills/clips survive)
        if external:
            print(f"[queue] job {job_id} stopped here: {external} by the self-heal", flush=True)
            await _settle_tokens(job, False, "set aside by the self-heal")
            return  # the self-heal already wrote the job and story state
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


async def _watch_external_stops():
    """Every 30 s: a job this process runs whose document another process moved off "running" (health.py self-heal)
    is stopped here — its handler task cancelled — without restarting the API."""
    while True:
        await asyncio.sleep(30)
        try:
            if not _RUNNING_TASKS:
                continue
            async for j in db.jobs.find({"_id": {"$in": list(_RUNNING_TASKS)}, "status": {"$in": ["queued", "cancelled"]}},
                                        {"status": 1}):
                task = _RUNNING_TASKS.get(j["_id"])
                if task and not task.done() and j["_id"] not in _EXTERNAL_STOP:
                    _EXTERNAL_STOP[j["_id"]] = j["status"]
                    CANCELLED.add(str(j["_id"]))
                    log.warning("job %s was set %s from outside — stopping its run here", j["_id"], j["status"])
                    task.cancel()
        except Exception as e:
            log.error("external-stop watch failed: %s", e)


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
    asyncio.create_task(_watch_external_stops())
    HEARTBEAT["workers"] = n
    HEARTBEAT["last_beat"] = now()
    print(f"[queue] started {n} workers (JOB_WORKERS={os.environ.get('JOB_WORKERS', 'unset')})", flush=True)
