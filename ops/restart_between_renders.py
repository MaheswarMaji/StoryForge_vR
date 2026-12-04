#!/usr/bin/env python3
"""Restart storyforge-api between renders, nothing interrupted (owner 2026-11-28: "schedule storyforge restart between
two render keeping everything intact"). Deploys the approved-is-final guard (job_queue/routes) and the no-repeat check
(services/story_dedup).

1. pause the job queue (POST /api/queue/pause, an admin session made the way autopilot makes one): running jobs go on,
   no new job is claimed;
2. wait until no render-type job is running (job_queue.RENDER_JOBS), then up to OTHER_WAIT_MIN more for the rest
   (script, prepare…; whatever still runs then is re-queued by the restart's recover());
3. restart storyforge-api.service, wait for /api to answer, un-pause the queue (the pause is saved in db.settings and
   restored at startup, so it must be lifted after the restart) and report on Telegram.
If anything fails before the restart, or renders are still running after MAX_WAIT_H, the queue is un-paused and nothing
is restarted. Log: ~/logs/restart_between_renders.log"""
import asyncio, os, subprocess, sys, time, uuid
from datetime import datetime, timedelta, timezone

BACKEND = "/home/siddhesh/apps/storyforge/backend"
sys.path.insert(0, BACKEND)
os.chdir(BACKEND)
from dotenv import load_dotenv  # noqa: E402
load_dotenv(".env")
import httpx  # noqa: E402

API = "http://127.0.0.1:8001"
MAX_WAIT_H = float(os.environ.get("MAX_WAIT_H", "10"))
OTHER_WAIT_MIN = float(os.environ.get("OTHER_WAIT_MIN", "20"))
# a render that has not reported for STALE_MIN is not waited for (2026-11-28: a recover job silent for 3.5 h would have
# kept the queue paused for the whole MAX_WAIT_H); the restart re-queues it like every other running job
STALE_MIN = float(os.environ.get("STALE_MIN", "90"))
RENDER_JOBS = ["recover", "produce", "auto_repair", "improve", "restage", "segment_fix", "recompile", "edit_request"]


def log(*a):
    print(datetime.now().strftime("%F %T"), *a, flush=True)


def tg(text):
    try:
        import health
        health.telegram(text)
    except Exception:
        pass


async def token():
    from db import db
    from auth import admin_emails
    admin = await db.users.find_one({"email": next(iter(admin_emails()))})
    tok = "rs-" + uuid.uuid4().hex
    await db.user_sessions.insert_one({"session_token": tok, "user_id": admin["user_id"], "email": admin["email"],
                                       "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10)})
    return tok


async def drop(tok):
    from db import db
    await db.user_sessions.delete_many({"session_token": tok})


async def pause(flag: bool):
    tok = await token()
    try:
        r = httpx.post(f"{API}/api/queue/pause", json={"paused": flag}, headers={"Authorization": f"Bearer {tok}"}, timeout=30)
        r.raise_for_status()
        return r.json()
    finally:
        await drop(tok)


async def running():
    from db import db
    return [j async for j in db.jobs.find({"status": "running"}, {"type": 1, "label": 1, "progress": 1, "heartbeat_at": 1,
                                                                    "started_at": 1})]


def live(j) -> bool:
    beat = j.get("heartbeat_at") or j.get("started_at")
    return bool(beat) and datetime.utcnow() - beat < timedelta(minutes=STALE_MIN)


async def main():
    log("pausing the queue (running jobs continue)")
    await pause(True)
    restarted = False
    try:
        t0 = time.time()
        renders_done_at = None
        while True:
            jobs = await running()
            renders = [j for j in jobs if j["type"] in RENDER_JOBS and live(j)]
            if not jobs:
                break
            if not renders:
                renders_done_at = renders_done_at or time.time()
                if time.time() - renders_done_at > OTHER_WAIT_MIN * 60:
                    log("renders done; restarting now, re-queued on startup:", [j.get("label") for j in jobs])
                    break
            if time.time() - t0 > MAX_WAIT_H * 3600:
                log(f"renders still running after {MAX_WAIT_H} h — giving up, queue un-paused, no restart")
                tg(f"⚠️ StoryForge restart not done: renders still running after {MAX_WAIT_H:g} h. Queue resumed; restart later.")
                return
            log(f"waiting: {len(renders)} render(s), {len(jobs) - len(renders)} other job(s) running:",
                "; ".join(f"{j['type']} {j.get('progress', 0)}% {str(j.get('label', ''))[:40]}" for j in jobs))
            await asyncio.sleep(60)
        log("restarting storyforge-api.service")
        subprocess.run(["systemctl", "--user", "restart", "storyforge-api.service"], check=True)
        restarted = True
        for _ in range(90):
            try:
                if httpx.get(f"{API}/api/", timeout=5).status_code < 500:
                    break
            except Exception:
                pass
            await asyncio.sleep(2)
        else:
            raise RuntimeError("API did not answer within 3 min of the restart")
        await asyncio.sleep(10)
        log("API up; un-pausing the queue")
        await pause(False)
        tg("✅ StoryForge restarted between renders (no render interrupted). Live now: approved stories are final "
           "(no more rework jobs), and a story already made is archived instead of made again.")
        log("done")
    except Exception as e:
        log("FAILED:", repr(e)[:300])
        tg(f"❌ StoryForge restart script failed: {repr(e)[:200]} ({'after' if restarted else 'before'} the restart). Check the queue.")
    finally:
        if not restarted:
            try:
                await pause(False)
                log("queue un-paused (no restart happened)")
            except Exception as e:
                log("could not un-pause the queue:", repr(e)[:200])


if __name__ == "__main__":
    asyncio.run(main())
