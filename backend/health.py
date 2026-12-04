"""StoryForge component health — modelled on RLKB's rlkb.health (owner request 2026-10-20).

Every 5 minutes (`python health.py check`, timer storyforge-health) each component gets a verdict from its own record of
real work, not just "is the process up":
  green  working, or idle with nothing to do
  amber  degraded or paused for a known reason (queue paused by an admin, slow, a scene waiting for human review)
  red    FAILED (service/endpoint down) or STUCK (work waiting, nothing done for longer than normal)
The snapshot is cached in db.settings {"key": "health"} for the Admin console. Telegram, as RLKB (rlkb/alerts.py):
one alert when a component is red for 30 min (or amber for 6 h), a daily reminder while it lasts, one "resolved" after
3 consecutive clear checks (no flapping); render failures and finished videos are reported as they happen; every
message is logged in db.ops_events. At 08:05 IST `python health.py digest` sends status + yesterday's numbers.
`python health.py test` sends a test message; `python health.py report` the full current report.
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
    lock = (await db.settings.find_one({"key": "production_lock"})) or {}
    if queued and not running and oldest_q > 15 and lock.get("locked"):
        # held by the owner's production lock, not a dead worker (2026-10-25 the alert said "no worker" for 5 h)
        allow = list(lock.get("allow") or [])
        from job_queue import GENERATION_JOBS
        held = [j for j in queued if j.get("ref_id") not in allow and j["type"] in GENERATION_JOBS]
        if held:
            return comp("job_queue", AMBER, f"{len(held)} job(s) held by the production lock for {oldest_q:.0f} min"
                        + ("" if lock.get("background") else " — background mode is off"), **detail)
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


async def check_video_quality(db):
    """Final quality gate pass rate over the last 7 days (RLKB-style QC success rate)."""
    since = _now() - timedelta(days=7)
    rows = [s.get("media", {}).get("quality") async for s in db.stories.find(
        {"media.quality.checked_at": {"$gte": since.isoformat()}}, {"media.quality": 1})]
    rows = [r for r in rows if r]
    if len(rows) < 3:
        return comp("video_quality", GREEN, f"{len(rows)} gated video(s) in 7 days — too few to judge")
    ok = sum(1 for r in rows if r.get("ok"))
    rate = ok / len(rows)
    worst = {}
    for r in rows:
        for b in r.get("blocking") or []:
            worst[b] = worst.get(b, 0) + 1
    top = ", ".join(f"{k} ×{v}" for k, v in sorted(worst.items(), key=lambda kv: -kv[1])[:3])
    status = GREEN if rate >= 0.7 else AMBER if rate >= 0.4 else RED
    return comp("video_quality", status, f"{ok}/{len(rows)} videos passed the quality gate ({rate:.0%})"
                + (f"; failing most: {top}" if top else ""))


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


async def check_voice():
    """Edge neural voices (the channel's Hindi narrators) — 2026-10-26: the network's transparent Squid proxy could not
    reach speech.platform.bing.com and answered the TLS handshake with a plain-text 503; the voice router fell back to
    Kokoro for one Yayati scene. A real TLS handshake, as edge_tts makes it."""
    import socket
    import ssl

    def probe():
        ctx = ssl.create_default_context()
        with socket.create_connection(("speech.platform.bing.com", 443), timeout=8) as raw:
            with ctx.wrap_socket(raw, server_hostname="speech.platform.bing.com"):
                return True
    try:
        await asyncio.to_thread(probe)
        return comp("edge_voices", GREEN, "speech.platform.bing.com reachable")
    except Exception as e:
        return comp("edge_voices", RED, f"Edge voices unreachable ({str(e)[:90]}) — new narration falls back to Kokoro; "
                    "the final gate re-voices those scenes once Edge is back")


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
                                 check_review(db), check_models(), check_assets(db), check_video_quality(db), check_voice(),
                                 return_exceptions=True)
    comps = []
    for p in parts:
        comps.append(p if isinstance(p, dict) else comp("checker", AMBER, f"check crashed: {str(p)[:160]}"))
    comps += [check_studio_queue(), check_disk()]
    worst = RED if any(c["status"] == RED for c in comps) else AMBER if any(c["status"] == AMBER for c in comps) else GREEN
    return {"checked_at": _now().isoformat(), "overall": worst, "components": comps}


def telegram(text: str) -> bool:
    """Send via StoryForge's own bot (@StoryForge_admn_bot); fall back to the RLKB bot when it cannot deliver
    (e.g. the owner has not pressed Start in the new bot yet — Telegram then answers "chat not found")."""
    import httpx
    chat = os.environ.get("SF_ALERT_TELEGRAM_CHAT_ID")
    for tok in (os.environ.get("SF_ALERT_TELEGRAM_BOT_TOKEN"), os.environ.get("SF_ALERT_TELEGRAM_FALLBACK_TOKEN")):
        if not (tok and chat):
            continue
        try:
            r = httpx.post(f"https://api.telegram.org/bot{tok}/sendMessage", timeout=30,
                           data={"chat_id": chat, "text": text[:3900], "disable_web_page_preview": "true"})
            if r.status_code == 200:
                return True
        except Exception:
            pass
    return False


# ---------- alerts: the RLKB state machine (rlkb/alerts.py _alert) ----------
CLEAR_CHECKS = 3            # "resolved" only after this many consecutive clear checks (5 min apart): no flapping
AMBER_ALERT_HOURS = 6       # amber is a known/degraded state: alert only when it persists this long


async def _event(db, kind: str, detail: str):
    await db.ops_events.insert_one({"at": _now(), "event": kind, "detail": detail[:2000]})


async def _alert(db, key: str, firing: bool, title: str, body: str, recovered: str = "", clear_checks: int = CLEAR_CHECKS):
    """One message when `key` starts firing, a daily reminder while it fires, one "resolved" once it has been clear for
    `clear_checks` consecutive checks. State in db.settings {"key": "alerts"}; every message logged in db.ops_events."""
    doc = (await db.settings.find_one({"key": "alerts"})) or {}
    st = (doc.get("state") or {}).get(key) or {}
    now, msg = _now(), None
    if not firing and st.get("firing") and st.get("notified") and st.get("clear_count", 0) + 1 < clear_checks:
        st["clear_count"] = st.get("clear_count", 0) + 1      # clear, but not long enough to say "resolved"
    elif firing:
        st["clear_count"] = 0
        last = st.get("last_sent_at")
        if not st.get("firing") or not last or _mins(last) >= 24 * 60:
            msg = (f"🔁 StoryForge reminder: {title}" if st.get("firing") and st.get("notified") else f"🔴 StoryForge alert: {title}")
            if telegram(f"{msg}\n{body}\n{PUBLIC_URL}/admin"):
                st.update(last_sent_at=now.isoformat(), notified=True)
        if not st.get("firing"):
            st["since"] = now.isoformat()
        st.update(firing=True, title=title, detail=body[:1500])
    elif st.get("firing") and not st.get("notified"):         # never reached the user: end quietly
        st = {"firing": False, "recovered_at": now.isoformat()}
    elif st.get("firing"):
        msg = f"✅ StoryForge resolved: {st.get('title') or key}"
        telegram(f"{msg}\n{recovered or 'Back to normal.'}")
        st = {"firing": False, "recovered_at": now.isoformat()}
    st["checked_at"] = now.isoformat()
    await db.settings.update_one({"key": "alerts"}, {"$set": {f"state.{key}": st}}, upsert=True)
    if msg:
        await _event(db, "ALERT", f"{msg} — {body[:300]}")


async def _component_alerts(db, snap: dict, prev: dict):
    since = prev.get("since") or {}           # component -> {"status", "since"}: how long it has been non-green
    now = _now().isoformat()
    for c in snap["components"]:
        s = since.get(c["name"]) or {}
        if c["status"] != s.get("status"):
            s = {"status": c["status"], "since": now}
        since[c["name"]] = s
        mins = _mins(s["since"])
        firing = (c["status"] == RED and mins >= RED_ALERT_MINUTES) or (c["status"] == AMBER and mins >= AMBER_ALERT_HOURS * 60)
        await _alert(db, f"component:{c['name']}", firing,
                     f"{c['name']} {c['status'].upper()} for {mins / 60:.1f} h" if mins >= 90 else f"{c['name']} {c['status'].upper()} for {mins:.0f} min",
                     c["summary"], recovered=f"{c['name']}: {c['summary']}")
    return since


async def _pipeline_events(db, last_ts):
    """Render outcomes since the previous check: failures (with reason) and videos ready for review."""
    if os.environ.get("SF_ALERT_EVENTS", "1") == "0":
        return
    since = _aware(last_ts) or (_now() - timedelta(minutes=10))
    async for j in db.jobs.find({"type": {"$in": ["produce", "segment_fix", "edit_request", "auto_repair"]},
                                 "finished_at": {"$gt": since.replace(tzinfo=None)}}):
        s = await db.stories.find_one({"_id": j.get("ref_id")}, {"title_english": 1, "title_hindi": 1, "status": 1, "stage": 1})
        if not s:
            continue
        title = s.get("title_english") or s.get("title_hindi") or s["_id"]
        link = f"{PUBLIC_URL}/stories/{s['_id']}"
        if j["status"] == "failed":
            text = f"❌ StoryForge render failed: {title}\n{str(j.get('error') or s.get('stage') or '')[:400]}\n{link}"
        elif j["status"] == "done" and j["type"] in ("produce", "auto_repair"):
            stage = s.get("stage") or ""
            if "automatic repair queued" in stage:
                text = f"🔧 StoryForge quality gate failed — auto-repair queued: {title}\n{stage}\n{link}"
            else:
                icon = "🎬" if s.get("status") == "in_review" else "⚠️"
                what = "repaired video" if j["type"] == "auto_repair" else "video"
                text = f"{icon} StoryForge {what} ready ({s.get('status')}): {title}\n{stage}\n{link}"
        else:
            continue
        telegram(text)
        await _event(db, "RENDER", text)


HEAL_MINUTES = int(os.environ.get("HEALTH_SELF_HEAL_MINUTES", "120"))
ORPHAN_MINUTES = int(os.environ.get("HEALTH_ORPHAN_MINUTES", "45"))
# Paused jobs and jobs held by a series gate or release schedule still have an owner in the queue.
LIVE_JOB_STATUSES = ["queued", "running", "paused_owner", "held_series", "held"]


async def self_heal(db):
    """Unattended recovery for a stalled render (owner 2026-10-23: the pipeline must run daily without help). A render
    with no progress for HEAL_MINUTES is re-queued ONCE (same job id; cached stills/clips survive). If the same job
    stalls again, its story is set aside (needs_rework, reason recorded) and the job cancelled, so the one-at-a-time
    autopilot moves on to the next story. Every action goes to Telegram.
    2026-12-04: no API restart any more — the API stops the job's run itself (job_queue._watch_external_stops). Each
    restart killed every other running job and sent renders back through the CPU fact check (18 restarts
    2026-11-29..12-03). An API that stops answering is still restarted by the narrow check in main(). The stall count
    is per job (was per story and never reset: a story re-queued days later was set aside at its first stall)."""
    # a story left "rendering" with no job behind it (a cancelled/killed job) is closed — 8 such stories from September
    # were still "rendering" on 2026-10-23. Was 6 h; 2026-10-25 such a story held the calibration lock for all of it.
    from datetime import timedelta
    async for st in db.stories.find({"status": "rendering", "updated_at": {"$lt": _now() - timedelta(minutes=ORPHAN_MINUTES)}},
                                    {"title_english": 1, "stage": 1}):
        if not await db.jobs.count_documents({"ref_id": st["_id"], "status": {"$in": LIVE_JOB_STATUSES}}):
            await db.stories.update_one({"_id": st["_id"]}, {"$set": {
                "status": "failed", "error": f"render state orphaned: no job has been running for it for {ORPHAN_MINUTES} min",
                "stage": f"Orphaned at: {str(st.get('stage') or '')[:80]}"}})
            await _event(db, "SELF_HEAL", f"closed orphaned render state of {st.get('title_english') or st['_id']}")
    for j in await db.jobs.find({"status": "running", "type": {"$in": ["produce", "auto_repair", "restage"]}}).to_list(10):
        idle = _mins(j.get("heartbeat_at") or j.get("started_at"))
        if idle < HEAL_MINUTES:
            continue
        sid = j.get("ref_id")
        st = (await db.stories.find_one({"_id": sid}, {"title_english": 1, "stage": 1})) or {}
        name, stage = st.get("title_english") or sid, str(st.get("stage") or "")[:80]
        heal_id = f"job:{j['_id']}"
        heals = int(((await db.ops_self_heal.find_one({"_id": heal_id})) or {}).get("count") or 0)
        await db.ops_self_heal.update_one({"_id": heal_id}, {"$inc": {"count": 1}, "$set": {"at": _now(), "story": sid}}, upsert=True)
        if heals == 0:
            await db.jobs.update_one({"_id": j["_id"], "status": "running"}, {"$set": {
                "status": "queued", "stage": f"Re-queued by the self-heal (no progress for {idle:.0f} min)",
                "heartbeat_at": _now()}})
            await _event(db, "SELF_HEAL", f"re-queued: render of {name} had no progress for {idle:.0f} min")
            telegram(f"🔧 StoryForge self-heal: the render of “{name}” made no progress for {idle:.0f} min (stage: {stage}). "
                     "Re-queued once; it resumes from its cached work. Other jobs keep running.")
        else:
            await db.jobs.update_one({"_id": j["_id"]}, {"$set": {"status": "cancelled", "error": "stalled twice (self-heal)"}})
            await db.stories.update_one({"_id": sid}, {"$set": {"status": "needs_rework", "stage": f"Stalled twice at: {stage}"}})
            await _event(db, "SELF_HEAL", f"set aside {name}: stalled twice")
            telegram(f"⚠️ StoryForge self-heal: the render of “{name}” stalled again after its re-queue (stage: {stage}). "
                     "Set aside as needs-rework; the autopilot continues with the next story.")


async def check():
    from db import db
    snap = await snapshot(db)
    prev = (await db.settings.find_one({"key": "health"})) or {}
    # narrow self-healing: an API that stops answering twice in a row is restarted
    for c in snap["components"]:
        if c["status"] == RED and c.get("restartable") and any(p["name"] == c["name"] and p["status"] == RED
                                                                for p in prev.get("components", [])):
            subprocess.run(["systemctl", "--user", "restart", "storyforge-api.service"], timeout=60)
            c["summary"] += " — restarted automatically"
            await _event(db, "SELF_HEAL", f"API restarted: {c['summary']}")
    since = await _component_alerts(db, snap, prev)
    await _pipeline_events(db, prev.get("checked_at"))
    await db.settings.update_one({"key": "health"}, {"$set": {**snap, "since": since}}, upsert=True)
    await self_heal(db)
    await revoice_when_edge_back(db, snap)
    print(json.dumps({"overall": snap["overall"], "components": {c["name"]: c["status"] for c in snap["components"]}}))


async def revoice_when_edge_back(db, snap):
    """Edge outages (2026-10-26: the network proxy dropped speech.platform.bing.com for hours) leave scenes voiced by the
    Kokoro fallback; the final gate holds them (voice_engine). Once Edge answers again, each held/in-review video gets
    ONE voice-only repair of exactly those scenes (at most every 6 h per story). Approved/published videos are not touched."""
    if not any(c["name"] == "edge_voices" and c["status"] == GREEN for c in snap["components"]):
        return
    from job_queue import enqueue
    from services.ocr import MEDIA_ROOT
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    queued = []
    async for st in db.stories.find({"status": {"$in": ["needs_rework", "in_review"]},
                                     "updated_at": {"$gte": now - timedelta(days=3)}},  # current work, not old leftovers
                                    {"script.chunks.voice": 1, "title_english": 1, "media.revoice_requested_at": 1,
                                     "media.narrator": 1}):
        if (st.get("media") or {}).get("narrator") == "local":
            continue  # narrated locally as a whole (pipeline._narrator): re-voicing scenes with Edge would mix voices
        last = (st.get("media") or {}).get("revoice_requested_at")
        if last and (now - last).total_seconds() < 6 * 3600:
            continue
        if await db.jobs.count_documents({"ref_id": st["_id"], "status": {"$in": LIVE_JOB_STATUSES}}):
            continue
        chunks = (st.get("script") or {}).get("chunks") or []
        aud = MEDIA_ROOT / "audio" / st["_id"]
        voiced = [i for i in range(len(chunks)) if (aud / f"{i:02d}.mp3").exists()]
        asked = any(str(c.get("voice") or "").startswith("edge:") for c in chunks)
        if not (asked or any((aud / f"{i:02d}.mp3.words.json").exists() for i in voiced)):
            continue
        redo = [i for i in voiced if not (aud / f"{i:02d}.mp3.words.json").exists()
                and (not asked or str(chunks[i].get("voice") or "").startswith("edge:") or not chunks[i].get("voice"))]
        if not redo:
            continue
        await enqueue("auto_repair", st["_id"], f"Re-voice {len(redo)} scene(s) with Edge (Edge reachable again)",
                      {"repair": {"voice": redo}})
        await db.stories.update_one({"_id": st["_id"]}, {"$set": {"media.revoice_requested_at": now}})
        queued.append(f"{(st.get('title_english') or st['_id'])[:40]}: scenes {[i + 1 for i in redo]}")
    if queued:
        telegram("🔊 Edge voices are back — re-voicing fallback scenes:\n" + "\n".join(queued))
        await _event(db, "SELF_HEAL", "Edge re-voice queued: " + "; ".join(queued)[:400])


async def digest():
    """Morning digest (RLKB style): status now + yesterday's numbers (IST day)."""
    from db import db
    today = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    t0, t1 = (today - timedelta(days=1)).astimezone(timezone.utc), today.astimezone(timezone.utc)
    n0, n1 = t0.replace(tzinfo=None), t1.replace(tzinfo=None)
    jobs = await db.jobs.find({"type": "produce", "finished_at": {"$gte": n0, "$lt": n1}}).to_list(1000)
    done = [j for j in jobs if j["status"] == "done"]
    failed = [j for j in jobs if j["status"] == "failed"]
    reasons = {}
    for j in failed:
        r = str(j.get("error") or "unknown").split(":")[0][:60]
        reasons[r] = reasons.get(r, 0) + 1
    held = await db.stories.count_documents({"status": "needs_rework"})
    review = await db.stories.count_documents({"status": "in_review"})
    published = await db.stories.count_documents({"status": "published", "updated_at": {"$gte": t0, "$lt": t1}})
    created = await db.stories.count_documents({"created_at": {"$gte": t0, "$lt": t1}})
    assets_new = await db.assets.count_documents({"created_at": {"$gte": t0, "$lt": t1}})
    assets_all = await db.assets.count_documents({})
    harvested = await db.assets.count_documents({"category": {"$in": ["story_scenes", "story_characters"]}, "created_at": {"$gte": t0, "$lt": t1}})
    demanded = await db.asset_subjects.count_documents({"created_at": {"$gte": t0, "$lt": t1}})
    std = [c async for c in db.characters.find({"owner_id": "standard"}, {"portraits": 1})]
    std_done = sum(1 for c in std if c.get("portraits"))
    try:
        from services import sfx
        sounds = sum(len(sfx.library_files(t)) for t in sfx.TAGS)
    except Exception:
        sounds = "?"
    a, b = t0.isoformat(), t1.isoformat()
    async def total(types):
        return sum([r["amount"] async for r in db.credit_ledger.find({"type": {"$in": types}, "created_at": {"$gte": a, "$lt": b}})])
    spent = -await total(["VIDEO_RESERVE"])
    refunded = await total(["VIDEO_REFUND", "VIDEO_PARTIAL_REFUND"])
    recharged = await total(["RECHARGE"])
    signups = await db.users.count_documents({"created_at": {"$gte": t0, "$lt": t1}})
    qrows = [s.get("media", {}).get("quality") async for s in db.stories.find(
        {"media.quality.checked_at": {"$gte": t0.isoformat(), "$lt": t1.isoformat()}}, {"media.quality": 1})]
    qn, qpass = len(qrows), sum(1 for r in qrows if r and r.get("ok"))
    try:
        from services import autopilot
        ap = await autopilot.status(days_ago=1)
    except Exception:
        ap = {}
    qrep = await db.jobs.count_documents({"type": "auto_repair", "finished_at": {"$gte": n0, "$lt": n1}})
    snap = (await db.settings.find_one({"key": "health"})) or {}
    comps = snap.get("components", [])
    n = {k: sum(c["status"] == k for c in comps) for k in (GREEN, AMBER, RED)}
    lines = [f"Status now: {n[GREEN]} green, {n[AMBER]} amber, {n[RED]} red."]
    lines += [f"  {'🔴' if c['status'] == RED else '🟠'} {c['name']}: {c['summary']}" for c in comps if c["status"] != GREEN]
    lines += [f"Yesterday ({(today - timedelta(days=1)).strftime('%d %b')}, IST):",
              f"  stories created: {created} · videos rendered: {len(done)} · failed: {len(failed)}"
              + (" (" + ", ".join(f"{k} ×{v}" for k, v in reasons.items()) + ")" if reasons else ""),
              f"  waiting: {review} in review · {held} need rework · published: {published}",
              f"  quality gate: {qpass}/{qn} passed" + (f" · auto-repairs {qrep}" if qrep else ""),
              f"  autopilot: {ap.get('ready_min', 0)} of {ap.get('target_min', 0)} min ready to post"
              f" ({ap.get('ready', 0)} videos, {ap.get('in_flight', 0)} in progress, {ap.get('rework', 0)} need rework)",
              f"  asset library: +{assets_new} (harvested {harvested}, new subjects requested {demanded}) → {assets_all} total",
              f"  standard characters with portraits: {std_done}/{len(std)} · sound effects: {sounds}",
              f"  tokens: {spent} reserved, {refunded} refunded · recharges {recharged} · new sign-ups {signups}"]
    text = "\n".join(lines)
    telegram(f"☀️ StoryForge morning digest — {datetime.now(IST).strftime('%d %b')}\n{text}")
    await _event(db, "MORNING_DIGEST", text)
    print(text)


async def report():
    """On-demand full health report (all components, live work) — `python health.py report`."""
    from db import db
    snap = await snapshot(db)
    icon = {GREEN: "🟢", AMBER: "🟠", RED: "🔴"}
    lines = [f"{icon[c['status']]} {c['name']}: {c['summary']}" for c in snap["components"]]
    running = [j async for j in db.jobs.find({"status": "running"}, {"type": 1, "label": 1, "stage": 1, "progress": 1})]
    queued = await db.jobs.count_documents({"status": "queued"})
    work = [f"  ▶ {j.get('label') or j['type']}: {str(j.get('stage') or '')[:90]} ({j.get('progress', 0)}%)" for j in running]
    try:
        from services import assets
        st = await assets.stats()
        lib = f"{st['done']}/{st['planned']} assets" + (" · PAUSED" if st["paused"] else "") + \
              (" · batch rendering" if st.get("pending_batch") else " · waiting for an idle GPU")
    except Exception as e:
        lib = f"unavailable ({str(e)[:60]})"
    n = {k: sum(c["status"] == k for c in snap["components"]) for k in (GREEN, AMBER, RED)}
    text = (f"🩺 StoryForge health report — {datetime.now(IST).strftime('%d %b %H:%M')} IST\n"
            f"Overall: {icon[snap['overall']]} {snap['overall'].upper()} ({n[GREEN]} green, {n[AMBER]} amber, {n[RED]} red)\n\n"
            + "\n".join(lines)
            + f"\n\nWork now: {len(running)} running, {queued} queued\n" + ("\n".join(work) + "\n" if work else "")
            + f"Asset library: {lib}\n{PUBLIC_URL}/admin")
    ok = telegram(text)
    print(text)
    print("sent" if ok else "NOT sent")


async def test():
    ok = telegram("🧪 StoryForge test message: Telegram alerts are wired (RLKB bot and chat).")
    print("sent" if ok else "NOT sent (check SF_ALERT_TELEGRAM_* in backend/.env)")


if __name__ == "__main__":
    asyncio.run({"check": check, "digest": digest, "test": test, "report": report}[sys.argv[1] if len(sys.argv) > 1 else "check"]())
