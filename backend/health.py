"""StoryForge component health — modelled on RLKB's rlkb.health (owner request 2026-10-20).

Every 5 minutes (`python health.py check`, timer storyforge-health) each component gets a verdict from its own record of
real work, not just "is the process up":
  green  working, or idle with nothing to do
  amber  degraded or paused for a known reason (queue paused by an admin, slow, a scene waiting for human review)
  red    FAILED (service/endpoint down) or STUCK (work waiting, nothing done for longer than normal)
The snapshot is cached in db.settings {"key": "health"} for the Admin console. A component red for more than 30 min
sends one Telegram alert (repeated daily while it lasts) and a "resolved" message when it recovers.
At 08:00 IST `python health.py digest` (timer storyforge-digest) sends yesterday's numbers.
Self-healing is deliberately narrow: the API is restarted when it stops answering twice in a row.
Alert channel: SF_ALERT_TELEGRAM_BOT_TOKEN / SF_ALERT_TELEGRAM_CHAT_ID in backend/.env (the RLKB bot and chat).
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))
import dotenv  # noqa: E402
dotenv.load_dotenv(BACKEND / ".env")

GREEN, AMBER, RED = "green", "amber", "red"
RED_ALERT_MINUTES = 30
STUCK_JOB_MINUTES = int(os.environ.get("HEALTH_STUCK_JOB_MINUTES", "60"))
IST = timezone(timedelta(hours=5, minutes=30))
PUBLIC_URL = os.environ.get("PUBLIC_BASE_URL", "https://storyforge.driftquant.com").rstrip("/")
STUDIO_JOBS = Path.home() / "studio/queue/jobs"


def _now():
    return datetime.now(timezone.utc)


def _aware(t):
    if isinstance(t, str):
        t = datetime.fromisoformat(t.replace("Z", "+00:00"))
    if isinstance(t, datetime) and t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t


def _mins(t) -> float:
    t = _aware(t)
    return round((_now() - t).total_seconds() / 60, 1) if t else 1e9


def _unit_active(name: str) -> bool:
    try:
        return subprocess.run(["systemctl", "--user", "is-active", name], capture_output=True, text=True,
                              timeout=10).stdout.strip() == "active"
    except Exception:
        return False


async def _http(url: str, timeout: float = 15) -> int:
    import httpx
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as c:
            return (await c.get(url)).status_code
    except Exception:
        return 0


def comp(name, status, summary, **extra):
    return {"name": name, "status": status, "summary": summary, **extra}


# ---------- checks ----------
async def check_api():
    code = await _http("http://127.0.0.1:8001/api/auth/me")
    if code in (200, 401):
        return comp("api", GREEN, "API answering")
    return comp("api", RED, f"API not answering (HTTP {code or 'no response'})", restartable=True)


async def check_site():
    code = await _http(PUBLIC_URL + "/")
    if code == 200:
        return comp("public_site", GREEN, f"{PUBLIC_URL} reachable")
    return comp("public_site", RED, f"{PUBLIC_URL} returned {code or 'no response'} (tunnel or Caddy down?)")


async def check_db(db):
    try:
        await db.command("ping")
        return comp("database", GREEN, "MongoDB answering")
    except Exception as e:
        return comp("database", RED, f"MongoDB not answering: {str(e)[:120]}")


async def check_queue(db):
    paused = bool(((await db.settings.find_one({"key": "queue"})) or {}).get("paused"))
    running = await db.jobs.find({"status": "running"}).to_list(50)
    queued = await db.jobs.find({"status": "queued"}).sort("created_at", 1).to_list(50)
    stuck = [j for j in running if _mins(j.get("heartbeat_at") or j.get("started_at")) > STUCK_JOB_MINUTES]
    oldest_q = _mins(queued[0]["created_at"]) if queued else 0
    detail = {"running": len(running), "queued": len(queued), "stuck": [f"{j['type']}: {j.get('label', '')[:60]}" for j in stuck]}
    if stuck:
        return comp("job_queue", RED, f"{len(stuck)} job(s) with no progress for {STUCK_JOB_MINUTES}+ min", **detail)
    if paused:
        return comp("job_queue", AMBER if queued else GREEN,
                    f"queue PAUSED by an admin — {len(queued)} job(s) waiting" if queued else "queue paused, nothing waiting", **detail)
    if queued and not running and oldest_q > 15:
        return comp("job_queue", RED, f"{len(queued)} job(s) waiting {oldest_q:.0f} min but no worker is running them", **detail)
    return comp("job_queue", GREEN, f"{len(running)} running, {len(queued)} queued", **detail)


async def check_renders(db):
    since = _now() - timedelta(hours=24)
    jobs = await db.jobs.find({"type": {"$in": ["produce", "segment_fix"]}, "finished_at": {"$gte": since}}).to_list(500)
    done = [j for j in jobs if j["status"] == "done"]
    failed = [j for j in jobs if j["status"] == "failed"]
    last_ok = max((_aware(j["finished_at"]) for j in done), default=None)
    detail = {"done_24h": len(done), "failed_24h": len(failed),
              "last_success": last_ok.isoformat() if last_ok else None,
              "recent_errors": [str(j.get("error", ""))[:160] for j in failed[-3:]]}
    if failed and len(failed) >= 3 and len(failed) > len(done):
        return comp("renders", RED, f"{len(failed)} of {len(jobs)} renders failed in 24 h", **detail)
    if failed:
        return comp("renders", AMBER, f"{len(failed)} of {len(jobs)} renders failed in 24 h", **detail)
    return comp("renders", GREEN, f"{len(done)} render(s) in 24 h, none failed" if jobs else "no renders in 24 h", **detail)


async def check_review(db):
    """Videos held back by character QC need a human — amber, not red: the safety net is working."""
    flagged = await db.stories.count_documents({"status": "needs_rework", "stage": {"$regex": "^Character QC"}})
    if flagged:
        return comp("character_qc", AMBER, f"{flagged} video(s) held back by character QC — open them and regenerate the flagged scene")
    return comp("character_qc", GREEN, "no videos held back by character QC")


def check_studio_queue():
    if not _unit_active("studio-queue-runner.service"):
        return comp("studio_gpu_queue", RED, "studio-queue-runner is not running — AI clips cannot render")
    jobs = []
    for f in STUDIO_JOBS.glob("*.json"):
        try:
            jobs.append(json.loads(f.read_text()) | {"_mtime": f.stat().st_mtime})
        except (OSError, ValueError):
            pass
    waiting = [j for j in jobs if j.get("status") in ("queued", "retry_pending")]
    running = [j for j in jobs if j.get("status") == "running"]
    old = [j for j in waiting if (datetime.now().timestamp() - j["_mtime"]) / 60 > 120 and not running]
    if (S := Path.home() / "studio/queue/HOLD").exists():
        return comp("studio_gpu_queue", AMBER, f"studio queue on HOLD ({len(waiting)} waiting) — {S}")
    if old:
        return comp("studio_gpu_queue", RED, f"{len(old)} studio job(s) waiting 2 h+ with the GPU idle")
    return comp("studio_gpu_queue", GREEN, f"{len(running)} running, {len(waiting)} waiting")


async def check_assets(db):
    """Idle-time asset generator: the timer must be enabled and its last tick recent; a batch must not hang."""
    if not _unit_active("storyforge-assets.timer"):
        return comp("asset_library", AMBER, "storyforge-assets.timer is not active — asset library is not growing")
    log = Path.home() / "logs/storyforge-assets.log"
    age = (datetime.now().timestamp() - log.stat().st_mtime) / 60 if log.exists() else 1e9
    if age > 30:
        return comp("asset_library", AMBER, f"last asset tick {age:.0f} min ago (expected every 5 min) — see {log}")
    done = await db.assets.count_documents({})
    pend = await db.asset_batches.find_one({"status": "submitted"}, sort=[("submitted_at", 1)])
    if pend and pend.get("submitted_at"):
        mins = (datetime.utcnow() - pend["submitted_at"].replace(tzinfo=None)).total_seconds() / 60
        if mins > 6 * 60:
            return comp("asset_library", AMBER, f"asset batch {pend['_id']} pending {mins / 60:.0f} h (GPU busy all along?)")
    paused = ((await db.settings.find_one({"key": "asset_gen"})) or {}).get("paused")
    return comp("asset_library", GREEN, f"{done} assets" + (" · generation PAUSED" if paused else ""))


async def check_models():
    from services import llm, studio_video, vision_qc
    url = llm.ollama_url()
    if not url:
        return comp("local_ai", RED, "OLLAMA_BASE_URL not set")
    try:
        import httpx
        async with httpx.AsyncClient(timeout=15) as c:
            tags = {m["name"] for m in (await c.get(f"{url}/api/tags")).json().get("models", [])}
    except Exception as e:
        return comp("local_ai", RED, f"Ollama at {url} not answering: {str(e)[:100]}")
    need = {os.environ.get("OLLAMA_MODEL", ""), vision_qc.MODEL} - {""}
    missing = sorted(m for m in need if m not in tags and f"{m}:latest" not in tags)
    ok, msg = studio_video.check()
    if missing:
        return comp("local_ai", RED, f"model(s) missing from Ollama: {', '.join(missing)}")
    if not ok:
        return comp("local_ai", RED, f"clip tool: {msg}")
    return comp("local_ai", GREEN, f"Ollama + {studio_video.clip_model()} clip model ready")


def check_disk():
    free = shutil.disk_usage("/").free / 2**30
    if free < 20:
        return comp("disk", RED, f"{free:.0f} GB free")
    if free < 60:
        return comp("disk", AMBER, f"{free:.0f} GB free")
    return comp("disk", GREEN, f"{free:.0f} GB free")


# ---------- run ----------
async def snapshot(db) -> dict:
    parts = await asyncio.gather(check_api(), check_site(), check_db(db), check_queue(db), check_renders(db),
                                 check_review(db), check_models(), check_assets(db), return_exceptions=True)
    comps = []
    for p in parts:
        comps.append(p if isinstance(p, dict) else comp("checker", AMBER, f"check crashed: {str(p)[:160]}"))
    comps += [check_studio_queue(), check_disk()]
    worst = RED if any(c["status"] == RED for c in comps) else AMBER if any(c["status"] == AMBER for c in comps) else GREEN
    return {"checked_at": _now().isoformat(), "overall": worst, "components": comps}


def telegram(text: str) -> bool:
    import httpx
    tok, chat = os.environ.get("SF_ALERT_TELEGRAM_BOT_TOKEN"), os.environ.get("SF_ALERT_TELEGRAM_CHAT_ID")
    if not (tok and chat):
        return False
    try:
        r = httpx.post(f"https://api.telegram.org/bot{tok}/sendMessage", timeout=30,
                       data={"chat_id": chat, "text": text[:3900], "disable_web_page_preview": "true"})
        return r.status_code == 200
    except Exception:
        return False


async def check():
    from db import db
    snap = await snapshot(db)
    prev = (await db.settings.find_one({"key": "health"})) or {}
    state = prev.get("alert_state") or {}  # name -> {"red_since", "alerted_at"}
    now = _now()
    for c in snap["components"]:
        st = state.get(c["name"]) or {}
        if c["status"] == RED:
            st.setdefault("red_since", now.isoformat())
            red_for = _mins(st["red_since"])
            # narrow self-healing: an API that stops answering twice in a row is restarted
            if c.get("restartable") and prev and any(p["name"] == c["name"] and p["status"] == RED
                                                     for p in prev.get("components", [])):
                subprocess.run(["systemctl", "--user", "restart", "storyforge-api.service"], timeout=60)
                c["summary"] += " — restarted automatically"
            due = red_for >= RED_ALERT_MINUTES and (not st.get("alerted_at") or _mins(st["alerted_at"]) > 24 * 60)
            if due and telegram(f"🔴 StoryForge: {c['name']} is RED for {red_for:.0f} min\n{c['summary']}"):
                st["alerted_at"] = now.isoformat()
            state[c["name"]] = st
        else:
            if st.get("alerted_at"):
                telegram(f"✅ StoryForge: {c['name']} recovered — {c['summary']}")
            state.pop(c["name"], None)
    await db.settings.update_one({"key": "health"}, {"$set": {**snap, "alert_state": state}}, upsert=True)
    print(json.dumps({"overall": snap["overall"], "components": {c["name"]: c["status"] for c in snap["components"]}}))


async def digest():
    """Morning summary of the previous IST day."""
    from db import db
    today = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    t0, t1 = (today - timedelta(days=1)).astimezone(timezone.utc), today.astimezone(timezone.utc)
    jobs = await db.jobs.find({"type": "produce", "finished_at": {"$gte": t0, "$lt": t1}}).to_list(1000)
    done = sum(j["status"] == "done" for j in jobs)
    failed = sum(j["status"] == "failed" for j in jobs)
    held = await db.stories.count_documents({"status": "needs_rework", "stage": {"$regex": "^Character QC"}})
    published = await db.stories.count_documents({"status": "published", "updated_at": {"$gte": t0, "$lt": t1}})
    snap = (await db.settings.find_one({"key": "health"})) or {}
    bad = [f"{c['name']}: {c['summary']}" for c in snap.get("components", []) if c["status"] != GREEN]
    telegram("☀️ StoryForge daily digest\n"
             f"Videos rendered: {done} · failed: {failed} · published: {published}\n"
             f"Held back by character QC: {held}\n"
             + ("Needs attention:\n- " + "\n- ".join(bad) if bad else "All components green."))


if __name__ == "__main__":
    asyncio.run({"check": check, "digest": digest}[sys.argv[1] if len(sys.argv) > 1 else "check"]())
