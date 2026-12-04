"""Autopilot: daily production (owner goals 2026-10-21: "daily … good quality, ready to post, viral type videos, tested
and QCed at every aspect"; then "at least three quality videos suitable to go viral, 4-10 min duration per day … keep
updating through Telegram").

tick() (timer storyforge-autopilot, every 20 min):
  1. autopilot stories with a finished script → queued for render (while fewer than MAX_BACKLOG renders are in flight)
  2. if today's (IST) ready + in-flight videos are fewer than VIDEOS_PER_DAY and the backlog allows → one new story
     from the topic queue (topics planned by the director model: viral angle, no repeats), length rotating through
     LENGTHS (4-10 min); every step is reported on Telegram, plus an evening summary (summary()).
Every video goes through the full built-in quality system (script gates, director, character/narration QC, final gate,
auto-repair). "Ready to post" = status in_review with a passing quality gate; publishing stays a human approval.
Load: at most MAX_BACKLOG renders in flight; clip coverage "mix" (key scenes animated) keeps one video at ~1-1.5 GPU-h.
"""
import datetime
import json
import os
import uuid
from datetime import timedelta, timezone

from db import db
from models import utcnow

IST = timezone(timedelta(hours=5, minutes=30))
# caste/community slurs that must never appear in a planned topic or hook (Hindi + romanised)
import re as _re
SLURS = _re.compile(r"चमार|भंगी|चूहड़ा|डोम\b|कंजर|chamar|bhangi|chuhra|kanjar|untouchable|अछूत|नीच जात", _re.I)
DEFAULTS = {"enabled": True, "videos_per_day": 3, "lengths": [300, 420, 240], "channels": ["vt-mythology_moral"],
            "length_seconds": 300, "daily_minutes": 16.0,
            "mode": "clip", "clip_coverage": "mix", "art_style": "painterly_cinematic", "multishot": "key",
            "template": "puranic_legend", "max_backlog": 2,
            # fal cloud clips while today's budget/credit lasts, then the local GPU (services/cloud_budget.py)
            "clip_engine": "cloud", "clip_cloud_model": "minimax_h3",
            "script_backlog": 0,
            # owner 2026-12-04: "As the channel name Shrimad Bhagwat katha, we will now onwards produce bhagwat stories …
            # no need to find new stories": when set, new videos come from this book's extracted stories, in book order
            # (skandha → adhyay → page), and no topics are planned
            "book_id": "",
            # book stories scripted at the same time (Gemini quota is the real limit; 1 = the old one-at-a-time rule)
            "max_scripting": 1,
            # book mode: stories kept on their way per format (Short / video) before another is scripted
            "book_depth": 3, "book_depth_short": 5, "max_scripting_short": 2, "max_scripting_video": 1}


def _clear_failed_stills(story_id: str) -> int:
    """The stills tool keeps a failed scene's attempt and never re-runs it ("retained job is not retried"); remove the
    attempts that produced no image so a retry draws them afresh. Finished scenes are kept."""
    from pathlib import Path
    from services import studio_local
    n = 0
    for run in (Path.home() / "studio/projects").glob(f"storyforge_{story_id}*/stills_v*/run_*"):
        before = len(list(run.glob("scenes/*/*")))
        studio_local._recover_interrupted(run, force=True)  # leaves a run with a live worker untouched
        n += before - len(list(run.glob("scenes/*/*")))
    return n


async def _free_gpu():
    """Stop an idle ComfyUI and unload every Ollama model from the GPU before a retry."""
    import httpx
    from services import studio_video, vision_qc
    try:
        async def _quiet(_t):
            return None
        await studio_video._release_comfy(_quiet)
    except Exception:
        pass
    try:
        await vision_qc.release_gpu()
    except Exception:
        pass
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            ps = (await c.get("http://127.0.0.1:11434/api/ps")).json().get("models", [])
            for m in ps:
                if m.get("size_vram"):
                    await c.post("http://127.0.0.1:11434/api/generate", json={"model": m["name"], "keep_alive": 0})
    except Exception:
        pass


def _tg(text: str):
    try:
        import health
        health.telegram(text)
    except Exception:
        pass


async def settings() -> dict:
    doc = (await db.settings.find_one({"key": "autopilot"})) or {}
    return {**DEFAULTS, **{k: v for k, v in doc.items() if k in DEFAULTS}}


def _today_bounds(days_ago: int = 0):
    now = datetime.datetime.now(IST) - timedelta(days=days_ago)
    t0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return t0.astimezone(timezone.utc), (t0 + timedelta(days=1)).astimezone(timezone.utc)


async def _weekly_cap_reached(channel_id) -> bool:
    """db.settings weekly_videos {channel id: n} (owner 2026-11-21: "make 5 mythology videos" a week, beside the
    50/50 GPU split with Ages of India): new renders started for that channel in the last 7 days. Repairs and
    re-renders of the same video do not count."""
    doc = await db.settings.find_one({"key": "weekly_videos"}) or {}
    cap = (doc.get("caps") or {}).get(str(channel_id))
    if not cap:
        return False
    # the cap yields the GPU to the other channel; it never leaves the GPU idle (owner 2026-11-07: "GPU never idle") —
    # while no other channel has a video waiting to render, this one goes on
    share = ((await db.settings.find_one({"key": "gpu_share"})) or {}).get("shares") or {}
    partners = [c for c in share if c != str(channel_id)]
    others = await db.stories.count_documents({"channel_id": {"$in": partners},
                                               "status": {"$in": ["script_ready", "rendering"]}})
    if not others:
        return False
    since = utcnow() - timedelta(days=7)
    ids = [x["_id"] async for x in db.stories.find({"channel_id": channel_id}, {"_id": 1})]
    # a video counts once it rendered (produce done in the window) or while it renders; failed attempts do not count
    done = await db.jobs.distinct("ref_id", {"type": "produce", "status": "done", "finished_at": {"$gte": since},
                                             "ref_id": {"$in": ids}})
    active = await db.jobs.distinct("ref_id", {"type": "produce", "status": {"$in": ["queued", "running"]},
                                               "ref_id": {"$in": ids}})
    return len(set(done) | set(active)) >= int(cap)


def _started(t0, t1) -> dict:
    """Autopilot stories begun in [t0, t1): created then, or a book story adopted then (it was extracted days earlier)."""
    return {"$or": [{"created_at": {"$gte": t0, "$lt": t1}}, {"adopted_at": {"$gte": t0, "$lt": t1}}]}


async def status(days_ago: int = 0) -> dict:
    cfg = await settings()
    t0, t1 = _today_bounds(days_ago)
    today = [s async for s in db.stories.find({"autopilot": True, **_started(t0, t1)},
                                              {"status": 1, "media.duration_sec": 1, "media.quality.ok": 1, "target_seconds": 1})]
    ready = [s for s in today if s.get("status") in ("in_review", "approved", "published")
             and ((s.get("media") or {}).get("quality") or {}).get("ok")]
    inflight = [s for s in today if s.get("status") in ("draft", "scripting", "script_ready", "rendering")]
    failed = [s for s in today if s.get("status") == "needs_rework"]
    ready_min = sum(((s.get("media") or {}).get("duration_sec") or 0) for s in ready) / 60
    planned_min = ready_min + sum((s.get("target_seconds") or cfg["length_seconds"]) for s in inflight) / 60
    rendering = await db.jobs.count_documents({"type": {"$in": ["produce", "auto_repair", "restage"]}, "status": {"$in": ["queued", "running"]}})
    return {"enabled": cfg["enabled"], "target_videos": cfg["videos_per_day"],
            "target_min": round(cfg["videos_per_day"] * sum(cfg["lengths"]) / len(cfg["lengths"]) / 60, 1),
            "ready_min": round(ready_min, 1),
            "planned_min": round(planned_min, 1), "ready": len(ready), "in_flight": len(inflight), "rework": len(failed),
            "renders_in_queue": rendering, "topics_queued": await db.autopilot_topics.count_documents({"used": False, "channel_key": {"$ne": MORAL_POOL}}),
            "moral_pool": await db.stories.count_documents({"moral_pool": True})}


VERIFY_PROMPT = """You are a scholar of the Puranas, the Ramayana, the Mahabharata, the Jatakas, the Panchatantra and
Indian regional folk traditions. A video channel wants to tell this story as an AUTHENTIC traditional episode:

{topic}

Is this a real, attested story, and is this summary faithful to it? Judge strictly:
- "authentic": the episode is told in a named source (book / parva / canto, or a named regional folk tradition) and
  every name, relationship, event and outcome in the summary matches it.
- "corrected": the episode is real, but the summary has wrong or invented details (a wrong relationship, an invented
  character, son or curse, a mixed-up episode). Give the faithful version.
- "invented": no such episode exists in any tradition you know, or it is a modern invention dressed up as tradition.
Return ONLY JSON: {{"verdict": "authentic|corrected|invented", "source": "<book and section, or the folk tradition>",
"summary": "<the faithful 4-6 sentence summary with the real names and events (for authentic: the summary itself)>",
"notes": "<what was wrong, if anything>"}}"""


# owner 2026-11-11: stories / topics that are not attested scripture are kept (held) as material for a moral-stories
# channel instead of being discarded; they must be re-framed as fables (no scripture claim) before use there.
MORAL_POOL = "moral_pool"
MORAL_POOL_STAGE = "Kept for a moral-stories channel: not an attested scripture story"


async def verify_topic(topic: str) -> dict:
    """Owner 2026-11-11 (root cause A): autopilot topics carried invented mythology (Madhavi made Yayati's wife; a son
    'Dhaumya' for Sukanya; Varaha in Muchukunda's story; a 'talking jackfruit tree'), so the fact check failed and the
    storyline check demanded invented events. One Gemini judgement per topic; never the local model (it invented them)."""
    from services import director
    r = await director.ask(VERIFY_PROMPT.format(topic=str(topic)[:3000]), system="You verify Indian traditional stories "
                           "precisely. JSON only.", local_session="verify-topic", require_cloud=True, local=False)
    verdict = str((r or {}).get("verdict") or "").strip().lower()
    return {"verdict": verdict if verdict in ("authentic", "corrected", "invented") else "unknown",
            "source": str((r or {}).get("source") or "")[:200], "summary": str((r or {}).get("summary") or "").strip(),
            "notes": str((r or {}).get("notes") or "")[:400]}


REWORK_SKIP = ("Cancelled", "Withdrawn")


async def _queue_audit_recheck():
    """Queue all unreviewed cuts and due retries; the worker limits concurrent audit calls."""
    from job_queue import enqueue
    from tools.free_audit import AUDIT_PROFILE

    counts = {"audits": 0, "recoveries": 0, "busy": 0, "already_checked": 0, "awaiting_cut": 0}
    if os.getenv("GEMINI_PAID_STILL_REPAIR") != "1" or os.getenv("GEMINI_REPAIR_ENABLED") != "1":
        return counts
    statuses = ["in_review", "needs_rework"]
    active = {"status": {"$in": ["queued", "running"]}}
    current_time = utcnow()
    query = {"status": {"$in": statuses}, "hold": {"$ne": True}, "mode": {"$nin": ["stock", "stitch"]}}
    async for story in db.stories.find(query).sort("updated_at", 1):
        sid = story["_id"]
        media = story.get("media") or {}
        final = media.get("final")
        quality = media.get("quality") or {}
        retry = media.get("audit_retry") or {}
        if str(story.get("stage") or "").startswith(REWORK_SKIP):
            continue
        if await db.jobs.count_documents({"ref_id": sid, **active}):
            counts["busy"] += 1
            continue
        if not final or media.get("final_stale"):
            from services.recovery import plan

            decision = plan(story)
            action = decision.get("action")
            label = "Prepare final cut for the Gemini review backlog"
            if action in {"produce", "recover", "improve"} and not await db.jobs.count_documents(
                    {"ref_id": sid, "label": label}):
                if await enqueue(action, sid, label):
                    counts["recoveries"] += 1
                    continue
            counts["awaiting_cut"] += 1
            continue
        if retry.get("final") == final:
            due = retry["due_at"]
            if due.replace(tzinfo=timezone.utc) > current_time:
                continue
        elif quality.get("final") == final and quality.get("gemini_audit_profile") == AUDIT_PROFILE and                 quality.get("gemini_audit_status") in {"reviewed", "unavailable"}:
            counts["already_checked"] += 1
            continue
        else:
            retry = {"final": final, "attempt": 0, "due_at": current_time, "allow_repair": True}
            result = await db.stories.update_one({"_id": sid, **query, "media.final": final,
                                                  "media.final_stale": {"$ne": True}},
                                                 {"$set": {"media.audit_retry": retry}})
            if not result.matched_count:
                continue
        if await enqueue("audit_recheck", sid, "Audit the current final video with Gemini",
                         payload={"final": final, "attempt": retry["attempt"]}):
            counts["audits"] += 1
    return counts


async def _queue_wanted_repair() -> bool:
    """A repair the gate planned while a job of the same story was still running (media.repair_wanted)."""
    from job_queue import enqueue
    s = await db.stories.find_one({"status": "needs_rework", "hold": {"$ne": True},
                                   "media.repair_wanted": {"$exists": True, "$ne": None}},
                                  {"title_english": 1, "media.repair_wanted": 1})
    if not s:
        return False
    plan = (s.get("media") or {}).get("repair_wanted") or {}
    if await db.jobs.count_documents({"ref_id": s["_id"], "status": {"$in": ["queued", "running"]},
                                      "type": {"$in": ["auto_repair", "improve", "produce"]}}):
        return False
    jid = await enqueue("auto_repair", s["_id"], f"Auto-repair: {s.get('title_english') or s['_id']}", payload={"repair": plan})
    if jid:
        await db.stories.update_one({"_id": s["_id"], "media.repair_wanted": plan}, {"$unset": {"media.repair_wanted": ""}})
        await db.jobs.update_one({"_id": jid}, {"$set": {"priority": -2}})  # before a long improvement round
    print(f"[autopilot] planned repair queued for {s['_id']}: {jid}", flush=True)
    return bool(jid)


async def _queue_improvement() -> bool:
    """A finished video the gate marked improve_wanted (virality below the floor, owner 2026-11-12 option b) gets its
    next improvement round (pipeline.improve_video: ≤2 rounds, kept only if the score rises)."""
    from job_queue import enqueue
    s = await db.stories.find_one({"autopilot": True, "status": "needs_rework", "hold": {"$ne": True},
                                   "media.improve_wanted": True}, {"title_english": 1, "improvements": 1})
    if not s or len(s.get("improvements") or []) >= 2:
        return False
    n = len(s.get("improvements") or []) + 1
    jid = await enqueue("improve", s["_id"], f"Virality improvement {n}/2: {s.get('title_english') or s['_id']}")
    if jid:
        await db.stories.update_one({"_id": s["_id"]}, {"$set": {"media.improve_wanted": False}})
    print(f"[autopilot] virality improvement round {n} queued for {s['_id']}: {jid}", flush=True)
    return bool(jid)


async def _sweep_rework() -> bool:
    """One sweep (see tick). A script that failed for its script (Revati: duplicate lines) goes back for a fresh
    script instead. Returns True when a repair was queued."""
    from job_queue import enqueue
    max_sweeps = int(os.environ.get("MAX_REWORK_SWEEPS", "2"))
    # Preflight failures have no final-video report and need a cast rebuild.
    from services.recovery import plan
    async for held in db.stories.find({"autopilot": True, "status": "needs_rework", "hold": {"$ne": True}, "media.preflight.ok": False}):
        if int(held.get("preflight_retries") or 0) >= 2:
            continue
        if await db.jobs.count_documents({"ref_id": held["_id"], "status": {"$in": ["queued", "running"]}}):
            continue
        decision = plan(held)
        if decision["action"] == "produce":
            jid = await enqueue("produce", held["_id"], decision["reason"])
            if jid:
                await db.stories.update_one({"_id": held["_id"]}, {"$inc": {"preflight_retries": 1}})
                return True
    # a render refused for its script is a script failure: the re-script path takes it (MAX_RESCRIPTS)
    async for s in db.stories.find({"autopilot": True, "status": "failed", "hold": {"$ne": True},
                                    "error": {"$regex": "^Script has|refusing to render"}}, {"title_english": 1}):
        await db.stories.update_one({"_id": s["_id"]}, {"$set": {"status": "script_failed",
                                                                 "stage": "Script rejected before rendering — a fresh script follows"}})
    best = None
    now = utcnow().replace(tzinfo=None)
    async for s in db.stories.find({"autopilot": True, "status": "needs_rework", "hold": {"$ne": True}},
                                   {"title_english": 1, "stage": 1, "media.quality": 1, "media.frame_qc": 1,
                                    "rework_sweeps": 1, "rework_swept_at": 1}):
        if str(s.get("stage") or "").startswith(REWORK_SKIP) or int(s.get("rework_sweeps") or 0) >= max_sweeps:
            continue
        last = s.get("rework_swept_at")
        if last and (now - last.replace(tzinfo=None)).total_seconds() < 6 * 3600:
            continue
        if await db.jobs.count_documents({"ref_id": s["_id"], "status": {"$in": ["queued", "running"]}}):
            continue
        q = (s.get("media") or {}).get("quality") or {}
        if not q.get("blocking") or set(q["blocking"]) <= {"fact_check", "viral_score"}:
            continue  # nothing a picture / voice repair can change: the owner decides (one Telegram from the gate)
        n = len(q.get("failed_scenes") or [])  # 0 = a text-only repair (Satrujit): cheapest, first
        if best is None or n < best[0]:
            best = (n, s)
    if not best:
        return False
    s = best[1]
    fq = (s.get("media") or {}).get("frame_qc") or {}
    recheck = sorted(int(k) for k, v in fq.items() if isinstance(v, dict) and not v.get("ok", True))
    jid = await enqueue("recover", s["_id"], f"Recheck and recover: {s.get('title_english') or s['_id']}")
    if jid:
        await db.stories.update_one({"_id": s["_id"]}, {"$set": {"media.auto_repairs": 0, "rework_swept_at": utcnow(),
            "stage": "Current quality recheck queued"}, "$inc": {"rework_sweeps": 1}})
    return bool(jid)


async def _plan_topics(cfg: dict, channel_key: str) -> int:
    """Director model proposes topics with a viral angle, avoiding recent titles — Gemini only, each with its named source,
    and each verified (verify_topic) before it is queued (2026-11-11)."""
    from services import director
    recent = [s.get("title_english") or s.get("title_hindi") async for s in
              db.stories.find({}, {"title_english": 1, "title_hindi": 1}).sort("created_at", -1).limit(80)]
    used = [t["topic"] async for t in db.autopilot_topics.find({}, {"topic": 1}).sort("created_at", -1).limit(200)]
    ch = await db.channels.find_one({"key": channel_key}) or {}
    # every video this channel has made, not only the last 80 titles (owner 2026-11-28: Yayati was planned again)
    from services import story_dedup
    made = [s.get("title_english") or s.get("title_hindi") for s in await story_dedup.produced(ch.get("_id"), {})]
    recent = list(dict.fromkeys([t for t in made + recent if t]))
    prompt = (f"Channel: {ch.get('name') or channel_key} ({ch.get('language', 'hi')}), audience: {ch.get('description', '')}.\n"
              f"Already made or planned (never repeat these stories): {json.dumps((recent + used)[:150], ensure_ascii=False)}\n\n"
              "Propose 8 NEW story topics for 4-10 minute vertical videos that can go viral: a lesser-known but authentic, "
              "eventful episode from the Puranas, Ramayana, Mahabharata or Indian folk tradition — rich enough for several "
              "twists, a strong conflict, a visual climax and one or two clear lessons. ONLY episodes that are really told "
              "in a source you can name — never invent or blend stories, characters, relationships, curses or offspring. "
              "For each: \"source\" (book and section, e.g. \"Mahabharata, Vana Parva — the Sukanya episode\", or the named "
              "regional folk tradition), \"topic\" (the episode, the main characters by name and the key events in 4-6 "
              "sentences, faithful to that source) and \"hook\" (the opening question or shock line). "
              "Respectful to every community: never use caste names as insults, slurs or derogatory words for any group, "
              "and avoid topics that demean a caste, religion or community. "
              "Return ONLY JSON: {\"topics\": [{\"source\": \"\", \"topic\": \"\", \"hook\": \"\"}]}")
    from services import channel_learning
    prompt += await channel_learning.prompt_block(("topic",))
    try:  # Gemini only: the local model invented 'rare' stories that the checks then rejected
        data = await director.ask(prompt, local_session="plan-topics", require_cloud=True, local=False)
    except director.CloudUnavailable:
        print("[autopilot] topic planning waits for Gemini (no local topics)", flush=True)
        return 0
    n = 0
    for t in (data.get("topics") or [])[:8]:
        topic = str(t.get("topic") or "").strip()
        if len(topic) < 30 or SLURS.search(f"{topic} {t.get('hook', '')}"):
            continue  # too thin, or contains a slur — never planned
        try:
            v = await verify_topic(f"Source given: {t.get('source', '')}\n{topic}")
        except director.CloudUnavailable:
            break  # the rest are verified on a later tick
        if v["verdict"] not in ("authentic", "corrected") or len(v["summary"]) < 30:
            # owner 2026-11-11: not for this scripture channel, but kept as moral-story material for another channel
            # (channel_key MORAL_POOL is no channel, so autopilot never picks it up by itself)
            print(f"[autopilot] topic kept for moral pool ({v['verdict']}): {topic[:80]} — {v['notes'][:120]}", flush=True)
            await db.autopilot_topics.insert_one({"_id": uuid.uuid4().hex[:16], "channel_key": MORAL_POOL, "topic": topic,
                                                  "from_channel": channel_key, "verified": v["verdict"],
                                                  "verify_notes": v["notes"], "hook": str(t.get("hook") or "")[:300],
                                                  "used": False, "created_at": utcnow()})
            continue
        await db.autopilot_topics.insert_one({"_id": uuid.uuid4().hex[:16], "channel_key": channel_key,
                                              "topic": v["summary"] if v["verdict"] == "corrected" else topic,
                                              "source": v["source"] or str(t.get("source") or "")[:200],
                                              "verified": v["verdict"], "verify_notes": v["notes"],
                                              "hook": str(t.get("hook") or "")[:300], "used": False, "created_at": utcnow()})
        n += 1
    return n


async def _create_story(cfg: dict, topic: dict, length: int = 0) -> str:
    import httpx
    from auth import admin_emails
    from services import templates
    admin = await db.users.find_one({"email": next(iter(admin_emails()))})
    token = "ap-" + uuid.uuid4().hex
    await db.user_sessions.insert_one({"session_token": token, "user_id": admin["user_id"], "email": admin["email"],
                                       "expires_at": datetime.datetime.now(timezone.utc) + timedelta(minutes=5)})
    try:
        prompt = templates.fill(cfg["template"], f"{topic['topic']} Hook: {topic.get('hook', '')}")
        async with httpx.AsyncClient(base_url="http://127.0.0.1:8001", headers={"Authorization": f"Bearer {token}"}, timeout=120) as c:
            r = await c.post("/api/stories/create", json={
                "title": "", "source_text": prompt, "channel_key": topic["channel_key"], "length_seconds": length or cfg["length_seconds"],
                "mode": cfg["mode"], "clip_coverage": cfg["clip_coverage"], "clip_engine": cfg.get("clip_engine", "studio"),
                "clip_cloud_model": cfg.get("clip_cloud_model", ""), "template": cfg["template"],
                "render": {"art_style": cfg["art_style"], "multishot": cfg["multishot"], "sfx": "auto", "motion": "parallax",
                           "transition": "dissolve", "finish": "cinematic"}})
            r.raise_for_status()
            sid = r.json()["story_id"]
    finally:
        await db.user_sessions.delete_many({"session_token": token})
    from services import channel_learning
    await db.stories.update_one({"_id": sid}, {"$set": {"autopilot": True, "autopilot_topic": topic["_id"],
                                                        "channel_playbook_version": await channel_learning.current_version(),
                                                        **({"topic_verified": topic["verified"], "topic_source": topic.get("source", "")}
                                                           if topic.get("verified") else {})}})
    await db.autopilot_topics.update_one({"_id": topic["_id"]}, {"$set": {"used": True, "story_id": sid, "used_at": utcnow()}})
    return sid


ACTIVE = ["draft", "scripting", "script_ready", "rendering", "in_review", "needs_rework"]


def _fmt(s: dict) -> str:
    return "short" if ((s.get("render") or {}).get("aspect") == "9:16") else "video"


async def _book_track(cfg: dict, room: set = frozenset({"short", "video"})) -> str | None:
    """Which format to script next (owner 2026-12-04: "Everyday try for 1 short and 1 video upload"): the one with
    fewer stories on their way (being scripted, waiting, rendering, in review or rework); none when
    both have book_depth already."""
    # owner 2026-12-04: "Shorts primarily bring more views and subscribers … if possible two shorts in a day" —
    # Shorts keep a deeper pipeline (book_depth_short) and win ties
    depth = {"short": int(cfg.get("book_depth_short") or 5), "video": int(cfg.get("book_depth") or 3)}
    n = {"short": 0, "video": 0}
    # only stories still being MADE count (in review / rework are finished or repaired separately — 15 old videos there
    # kept the video track "full" for good, 2026-12-04)
    q = {"autopilot": True, "hold": {"$ne": True}, "status": {"$in": ["draft", "scripting", "script_ready", "rendering"]}}
    async for s in db.stories.find(q, {"render.aspect": 1}):
        n[_fmt(s)] += 1
    # both tracks run in parallel (owner 2026-12-04: "keep shorts production and video production both running
    # parallel … 2 shorts and 1 video per day"): the one further below its depth goes next, Shorts on a tie
    open_ = [k for k in n if k in room and n[k] < depth[k]]
    return min(open_, key=lambda k: (n[k] / depth[k], k != "short")) if open_ else None


def _pos(ref: dict) -> tuple:
    return (int((ref or {}).get("division") or 0), int((ref or {}).get("chapter_from") or 0))


async def _release_book_turns(cfg: dict) -> list:
    """Earlier Bhagwat videos (made before the book plan) wait for their place in the book (owner 2026-12-04: "queue
    them when their turns come as per skanda and adhyay"): story.book_slot [skandha, adhyay], hold + wait_book_turn.
    One is released when the book's earliest story not yet taken up has reached its slot; it goes back to the status it
    had (script_ready → rendered next, needs_rework → repaired) and to the normal queue."""
    q = {"book_id": cfg["book_id"], "autopilot": {"$ne": True}, "hold": {"$ne": True},
         "status": {"$in": ["draft", "script_ready", "script_failed"]}, "bhagwat_plan.kind": "story"}
    nxt = await db.stories.find_one(q, {"source_ref": 1}, sort=[("page_start", 1)])
    cursor = _pos((nxt or {}).get("source_ref")) if nxt else (99, 999)
    out = []
    async for s in db.stories.find({"wait_book_turn": True, "hold": True}):
        slot = tuple(int(x) for x in (s.get("book_slot") or [99, 999])[:2])
        if slot <= cursor:
            await db.stories.update_one({"_id": s["_id"]}, {
                "$set": {"hold": False, "wait_book_turn": False, "status": s.get("held_prev_status") or "script_ready",
                         "stage": f"Its turn in the book (स्कन्ध {slot[0]} · अध्याय {slot[1]}) — queued"}})
            out.append(s["_id"])
            _tg(f"📖 Book order reached स्कन्ध {slot[0]} · अध्याय {slot[1]}: “{s.get('title_english') or s['_id']}” is queued")
    return out


async def _adopt_book_story(cfg: dict, fmt: str) -> dict | None:
    """The next story of cfg["book_id"] planned for this format (book order; story.bhagwat_plan from
    ops/bhagwat_20261204/classify.py) made an autopilot story and its script queued; None when none is left.
    Teaching passages and stories not yet planned are skipped. Shorts are 9:16 (at most 180 s), videos 16:9 (at most
    600 s), each told whole. A story the channel already made is archived by the duplicate check instead."""
    from job_queue import enqueue
    from services import channel_learning, story_dedup
    q = {"book_id": cfg["book_id"], "autopilot": {"$ne": True}, "hold": {"$ne": True},
         "status": {"$in": ["draft", "script_ready", "script_failed"]},
         "bhagwat_plan.kind": "story", "bhagwat_plan.format": fmt}
    async for s in db.stories.find(q).sort([("page_start", 1), ("created_at", 1)]):
        if await db.jobs.count_documents({"ref_id": s["_id"], "status": {"$in": ["queued", "running"]}}):
            continue  # its script is being written right now (a book auto-script) — taken on a later tick
        if await story_dedup.block_if_duplicate(s["_id"], "before scripting (book order)", judge=False):
            continue
        plan = s.get("bhagwat_plan") or {}
        length = int(plan.get("seconds") or (170 if fmt == "short" else 420))
        await db.stories.update_one({"_id": s["_id"]}, {"$set": {
            "autopilot": True, "autopilot_book": cfg["book_id"], "adopted_at": utcnow(), "release_format": fmt,
            # Shorts render first (the render queue sorts by render_priority, then age)
            **({"render_priority": 1} if fmt == "short" else {}),
            "status": "draft", "script": {}, "target_seconds": length, "error": "",
            "stage": f"Autopilot: Bhagwat {fmt} in book order — script queued",
            "mode": cfg["mode"], "clip_coverage": cfg["clip_coverage"], "clip_engine": cfg.get("clip_engine", "studio"),
            "clip_cloud_model": cfg.get("clip_cloud_model", ""), "template": cfg["template"],
            "render": {"art_style": cfg["art_style"], "multishot": cfg["multishot"], "sfx": "auto", "motion": "parallax",
                       "transition": "dissolve", "finish": "cinematic", "aspect": "9:16" if fmt == "short" else "16:9"},
            "channel_playbook_version": await channel_learning.current_version()}})
        await enqueue("script", s["_id"], f"Autopilot script (Bhagwat {fmt}): {(s.get('title_english') or s['_id'])[:40]}")
        return {**s, "target_seconds": length}
    return None


async def independent_count(channel_id: str) -> dict:
    """Independent (non-series) videos of a channel: finished (in review / approved / published) and rendering now.
    Test renders and anything before the channel went live (2026-10-21) do not count."""
    import datetime as _dt
    q = {"channel_id": channel_id, "series": {"$exists": False}, "teaser_of": {"$exists": False},
         "created_at": {"$gte": _dt.datetime(2026, 10, 21)}, "title_english": {"$not": {"$regex": "TEST", "$options": "i"}}}
    done = await db.stories.count_documents({**q, "status": {"$in": ["in_review", "approved", "published"]}})
    rendering = await db.stories.count_documents({**q, "status": "rendering"})
    return {"done": done, "rendering": rendering}


async def _series_gate():
    """Owner 2026-10-27: "first let the channel have at least 10 independent stories, then the Kapila series". A series
    held with series_gate {min_independent, channel} is released once that many independent videos are finished or
    rendering — the series then follows the 10th in order (render_priority), with no idle GPU in between."""
    held = await db.stories.find({"series_gate": {"$exists": True}, "hold": True}).to_list(50)
    gates = {}
    for s in held:
        g = s["series_gate"]
        gates.setdefault((g.get("channel"), int(g.get("min_independent") or 0)), []).append(s)
    for (ch, need), stories in gates.items():
        n = await independent_count(ch)
        if n["done"] + n["rendering"] < need:
            continue
        ids = [s["_id"] for s in stories]
        await db.stories.update_many({"_id": {"$in": ids}}, {"$set": {"hold": False, "stage": "Released: series after the "
                                                                                                f"{need} independent stories"},
                                                             "$unset": {"series_gate": ""}})
        await db.jobs.update_many({"ref_id": {"$in": ids}, "status": "held_series"}, {"$set": {"status": "cancelled"}})
        _tg(f"🎞 {need} independent stories reached ({n['done']} finished, {n['rendering']} rendering) — the "
            f"{len(ids)}-part series is released and renders next, in order.")


async def tick() -> dict:
    from job_queue import enqueue
    cfg = await settings()
    from job_queue import background_allowed
    if not await background_allowed():
        return {"reason": "production locked (pipeline calibration)"}
    if not cfg["enabled"]:
        return {"reason": "autopilot disabled"}
    queued = []
    try:  # the channel learns from its own YouTube numbers — in its own process, never blocking this tick
        from services import channel_learning
        channel_learning.spawn()
    except Exception as e:
        print(f"[autopilot] channel learning not started: {str(e)[:160]}", flush=True)
    try:  # held jobs with a release time (e.g. waiting for a Gemini voice quota reset) go back into the queue
        async for j in db.jobs.find({"status": "held", "release_after": {"$lte": utcnow()}}):
            await db.jobs.update_one({"_id": j["_id"], "status": "held"}, {"$set": {"status": "queued", "stage": "",
                                                                                 "released_at": utcnow()}})
            if j.get("ref_id"):
                await db.stories.update_one({"_id": j["ref_id"]}, {"$set": {"hold": False,
                                                                           "stage": "Queued (released on schedule)"}})
            print(f"[autopilot] released held job {j['_id']} ({j.get('label', '')[:60]})", flush=True)
            _tg(f"▶️ Released on schedule: {j.get('label', '')[:120]}")
    except Exception as e:
        print(f"[autopilot] held-job release failed: {str(e)[:160]}", flush=True)
    try:  # Shorts cut on the CPU from uploaded videos, and their upload slots (owner 2026-11-21)
        from services import shorts_cut
        sc = await shorts_cut.tick()
        if sc:
            print(f"[autopilot] shorts: {sc}", flush=True)
    except Exception as e:
        print(f"[autopilot] shorts step failed: {str(e)[:200]}", flush=True)
    try:
        from services import full_story_short
        await full_story_short.tick()
    except Exception as e:
        print(f"[autopilot] full-story release preparation failed: {e}", flush=True)
    try:  # Hindi + English caption tracks on uploaded videos (owner 2026-11-21)
        from services import subtitles
        st = await subtitles.tick()
        if st:
            print(f"[autopilot] subtitles: {st}", flush=True)
    except Exception as e:
        print(f"[autopilot] subtitles step failed: {str(e)[:200]}", flush=True)
    await _series_gate()
    # deferred scripts (strong model unavailable) retry every ~20 min, up to 6 times; rejected scripts: one re-script
    async for s in db.stories.find({"autopilot": True, "status": "draft", "script_deferred_at": {"$exists": True}, "hold": {"$ne": True}}):
        # scripts come only from Gemini now (2026-11-07): a topic waits up to a day for the free quota to reset
        # (~13:30 IST) instead of being dropped after 2 h or written by the weaker local model
        if int(s.get("script_deferrals") or 0) >= int(os.environ.get("SCRIPT_MAX_DEFERRALS", "75")):
            await db.stories.update_one({"_id": s["_id"]}, {"$set": {"status": "script_failed",
                                                                     "stage": "Script model unavailable for hours — topic dropped"}})
            continue
        # out of Gemini quota: nothing changes until Google's day resets — retrying every 20 min only used up the deferral
        # budget (4 topics reached #35-#59 of 75 on 2026-12-03 and would have been dropped)
        if any(w in str(s.get("stage") or "") for w in ("no Gemini key", "quota left today")):
            from services.director import _quota_day
            from datetime import timedelta
            if (s["script_deferred_at"].replace(tzinfo=None) - timedelta(hours=8)).strftime("%Y-%m-%d") == _quota_day():
                continue
        if (utcnow().replace(tzinfo=None) - s["script_deferred_at"].replace(tzinfo=None)).total_seconds() > 1100:
            await enqueue("script", s["_id"], f"Autopilot script retry #{int(s.get('script_deferrals') or 0) + 1}")
    # a rejected script gets up to MAX_RESCRIPTS fresh scripts (was 1: a re-script used early — Golden Fish was written before
    # the key-events fix and its topic was then dropped, 2026-11-11). Its topic is verified first: an invented story is
    # dropped instead of re-written (root cause A), a corrected one is re-written from the faithful summary.
    max_rescripts = int(os.environ.get("MAX_RESCRIPTS", "2"))
    async for s in db.stories.find({"autopilot": True, "status": "script_failed", "hold": {"$ne": True}}):
        if cfg.get("book_id") and not s.get("autopilot_book"):
            continue  # book mode: old planned topics are not re-written (owner 2026-12-04: the book's stories only)
        done = int(s.get("autopilot_rescripts") or (1 if s.get("autopilot_rescripted") else 0))
        if done >= max_rescripts:
            continue
        if not s.get("topic_verified"):
            topic = await db.autopilot_topics.find_one({"_id": s.get("autopilot_topic")}) or {}
            try:
                v = await verify_topic(topic.get("topic") or s.get("source_text") or "")
            except Exception as e:  # Gemini unavailable: decide on a later tick
                print(f"[autopilot] topic check of {s['_id']} waits ({str(e)[:80]})", flush=True)
                continue
            if v["verdict"] not in ("authentic", "corrected") or len(v["summary"]) < 30:
                await db.stories.update_one({"_id": s["_id"]}, {"$set": {
                    "hold": True, "topic_verified": v["verdict"], "moral_pool": True,
                    "stage": f"{MORAL_POOL_STAGE} ({v['verdict']}) — {v['notes'][:200]}"}})
                _tg(f"📚 Kept for a moral-stories channel — “{s.get('title_english') or s['_id']}” is not an attested "
                    f"scripture story: {v['notes'][:200]}")
                continue
            upd = {"topic_verified": v["verdict"], "topic_source": v["source"]}
            if v["verdict"] == "corrected":
                from services import templates
                upd["source_text"] = templates.fill(cfg["template"], f"{v['summary']} Hook: {topic.get('hook', '')}")
            await db.stories.update_one({"_id": s["_id"]}, {"$set": upd})
        # the cast is planned afresh too (2026-11-12): the old roster was pinned as "already established" and kept
        # the rejected topic's people — Usha & Aniruddha was re-written from the corrected source with Arjuna still
        # cast, Balarama / Pradyumna / Shiva missing and "Bana" while the script said "Banasura". Nothing was drawn yet.
        # age_states go too: they index the old script's scenes and cast (2026-11-22: Dhruva, Revati, Prahlad held).
        await db.stories.update_one({"_id": s["_id"]}, {"$set": {"status": "draft", "autopilot_rescripted": True,
                                                                 "autopilot_rescripts": done + 1, "script": {},
                                                                 "characters": []},
                                                        "$unset": {"flow_events": "", "library_refs": "", "age_states": "",
                                                                   "character_sheet": ""}})
        await enqueue("script", s["_id"], f"Autopilot re-script {done + 1}/{max_rescripts} after rejection")
    rendering = await db.jobs.count_documents({"type": {"$in": ["produce", "auto_repair", "restage"]}, "status": {"$in": ["queued", "running"]}})
    # a render that failed on a GPU / studio error gets ONE automatic retry after the GPU is cleared (2026-10-23: a CUDA
    # error in the stills batch left Garuda failed and nothing retried it)
    # up to MAX_RENDER_RETRIES (2026-11-12, was 1): Pramati's one retry hit the since-fixed stills-queue timeout and it
    # stayed failed at 14/37; Vishala (46/50) failed on a stalled voice engine, which was not retried at all. A retry
    # waits 30 min after the failure and reuses every finished scene.
    max_retries = int(os.environ.get("MAX_RENDER_RETRIES", "3"))
    async for s in db.stories.find({"autopilot": True, "status": "failed", "hold": {"$ne": True}}):
        done = int(s.get("render_retries") or (1 if s.get("render_retried") else 0))
        if done >= max_retries:
            continue
        age = (utcnow().replace(tzinfo=None) - (s.get("updated_at") or utcnow()).replace(tzinfo=None)).total_seconds()
        err = f"{s.get('error') or ''} {s.get('stage') or ''}"
        if any(k in err for k in ("STUDIO_FAILED", "CUDA", "out of memory", "Comfy", "studio", "ProviderFailure", "POLL_TIMEOUT",
                                  "Voice generation failed", "kokoro", "stalled")) and age > 1800 \
                and not await db.jobs.count_documents({"type": "produce", "status": {"$in": ["queued", "running"]}}):
            from services import studio_local
            if studio_local.stills_alive(s["_id"]):
                continue  # its stills batch is still drawing the other scenes — retry once it has ended
            await _free_gpu()
            cleared = _clear_failed_stills(s["_id"])
            await db.stories.update_one({"_id": s["_id"]}, {"$set": {"render_retried": True, "render_retries": done + 1,
                                                                     "status": "rendering", "error": "",
                                                                     "stage": f"Automatic retry {done + 1}/{max_retries} after a "
                                                                              "GPU/studio/voice error"}})
            await enqueue("produce", s["_id"], f"Autopilot retry {done + 1}/{max_retries}: {s.get('title_english') or s['_id']}")
            _tg(f"🔁 Autopilot: “{s.get('title_english') or s['_id']}” failed ({err.strip()[:100]}). Cleared the GPU and "
                f"retrying the render ({done + 1}/{max_retries}); finished scenes are reused.")
            break
    # rework sweeper (owner 2026-11-12: "how we can automate repairs so that quality improved and issues get redressed"):
    # when no render is queued or running, the stuck video closest to done (fewest failing scenes) gets a sweep — its
    # failing scenes are re-checked with the current checks first (checker errors clear without a redraw), then the
    # normal repair rounds (every blocking check has its repair). At most MAX_REWORK_SWEEPS per video, 6 h apart.
    # a free render slot with nothing waiting for it (2026-11-12: two slots, the GPU never waits on one job's CPU work)
    from job_queue import REPAIR_SLOTS
    # a repair the gate already planned (usually minutes of work) is queued at once, ahead of other repairs —
    # Satrujit's punctuation fix waited all night behind a queued virality round (2026-11-13)
    await _queue_audit_recheck()
    if await _queue_wanted_repair():
        rendering += 1
    # one repair waits at a time; it is claimed before any queued new render (job_queue.PRIORITY)
    if not await db.jobs.count_documents({"type": {"$in": ["auto_repair", "improve", "recover"]}, "status": "queued"}) \
            and await db.jobs.count_documents({"type": {"$in": ["auto_repair", "improve", "recover"]}, "status": "running"}) < REPAIR_SLOTS:
        if await _queue_improvement() or await _sweep_rework():
            rendering += 1
    # a BACKGROUND series (owner 2026-11-07: "Kapila … if nothing else is at the queue of the GPU, let that get produced
    # in background") renders only while no other story is waiting; its parts keep their order (render_priority)
    foreground = await db.stories.count_documents({"autopilot": True, "status": "script_ready", "hold": {"$ne": True},
                                                   "background_series": {"$ne": True}})
    # owner series first (render_priority, e.g. the Kapila parts in order), then oldest first
    async for s in db.stories.find({"autopilot": True, "status": "script_ready", "hold": {"$ne": True}}).sort(
            [("render_priority", -1), ("created_at", 1)]):
        if s.get("background_series") and foreground:
            continue
        if (s.get("target_seconds") or 0) < cfg["length_seconds"] - 30 and not s.get("autopilot_rescripted") \
                and not s.get("autopilot_book"):  # a book Short is short by design (owner 2026-12-04)
            # written for an older, shorter length setting (owner 2026-10-21: 3-4 min) — rewrite once before rendering
            await db.stories.update_one({"_id": s["_id"]}, {"$set": {"target_seconds": cfg["length_seconds"], "status": "draft",
                                                                     "autopilot_rescripted": True, "script": {}}})
            await enqueue("script", s["_id"], f"Autopilot re-script ({cfg['length_seconds']} s)")
            continue
        if rendering >= cfg["max_backlog"]:
            break
        if await _weekly_cap_reached(s.get("channel_id")):
            continue  # this channel has started its videos for the week (owner 2026-11-21: 5 mythology a week)
        if await db.jobs.count_documents({"type": "prepare", "ref_id": s["_id"], "status": {"$in": ["queued", "running"]}}):
            continue  # its script is being prepared right now — render it once that is done (never both at once)
        from services import story_dedup
        if await story_dedup.block_if_duplicate(s["_id"], "before rendering", judge=False):
            continue  # the same story was already made (owner 2026-11-28: Yayati was made again)
        await db.stories.update_one({"_id": s["_id"]}, {"$set": {"status": "rendering", "stage": "Queued (autopilot)", "error": ""}})
        if await enqueue("produce", s["_id"], f"Autopilot: {s.get('title_english') or s['_id']}"):
            queued.append(s["_id"])
            rendering += 1
            ch = (s.get("script") or {}).get("chunks") or []
            lessons = sum(1 for c in ch if (c.get("beat") or "") == "lesson")
            _tg(f"📝 Autopilot script ready → rendering: {s.get('title_hindi') or ''} / {s.get('title_english') or ''}\n"
                f"{len(ch)} scenes · ~{round((s.get('target_seconds') or 0) / 60, 1)} min · {lessons} lesson(s) · "
                f"director storyboard {((s.get('script') or {}).get('director') or {}).get('applied', 0)} scenes")
    # the CPU part of the next render (fact check, storyline, virality: 2-3 h) runs NOW, beside the current render, so the
    # next render starts drawing at once (owner 2026-11-07: "GPU never idle … parallely keep stories ready"); one at a time
    if not await db.jobs.count_documents({"type": "prepare", "status": {"$in": ["queued", "running"]}}):
        from pipeline import _editor_approved, _prepared, frames_pending
        async for s in db.stories.find({"autopilot": True, "status": "script_ready", "hold": {"$ne": True}}).sort(
                [("render_priority", -1), ("created_at", 1)]):
            # the still texts are prepared ahead too (2026-11-12), also for a script whose fact check is already done
            if (_prepared(s) or _editor_approved(s) or (s.get("script") or {}).get("imported_verbatim")
                    or ((s.get("target_seconds") or 0) < cfg["length_seconds"] - 30 and not s.get("autopilot_book"))) \
                    and not frames_pending(s):
                continue
            if await enqueue("prepare", s["_id"], f"Prepare ahead: {s.get('title_english') or s['_id']}"):
                break
    st = await status()
    created = None
    scripting = await db.stories.count_documents({"autopilot": True, "status": {"$in": ["draft", "scripting"]}})
    t0, t1 = _today_bounds()
    made_today = await db.stories.count_documents({"autopilot": True, **_started(t0, t1)})
    cap = 2 * cfg["videos_per_day"]  # never more than 2x the plan, even when videos fail the gate
    on_track = st["ready"] + st["in_flight"]
    # the next script is written (CPU/Gemini) while the current video renders, so it is ready the moment the GPU frees
    # up (owner 2026-10-26: "pipeline remain live always"); renders stay one at a time — queuing a render is gated by
    # max_backlog above, and only one story is ever being scripted
    # script backlog (owner 2026-10-26: "keep generating in CPU autopilot topics for next few days for the next set"): while
    # the GPU works through a long render queue, keep up to script_backlog finished scripts waiting — one written at a time
    # on the CPU/Gemini; renders still start one at a time, in order, via max_backlog above
    waiting = await db.stories.count_documents({"autopilot": True, "status": "script_ready", "series": {"$exists": False}})
    today_open = on_track < cfg["videos_per_day"] and made_today < cap
    backlog = int(cfg.get("script_backlog") or 0) > waiting
    if cfg.get("book_id"):
        await _release_book_turns(cfg)
        # book mode: one Short track and one video track, each kept book_depth deep (no topic planning)
        # scripting slots per track (owner 2026-12-04: Shorts and videos in parallel): three Shorts being written held
        # every slot and no video could start
        limit = {"short": int(cfg.get("max_scripting_short") or 2), "video": int(cfg.get("max_scripting_video") or 1)}
        busy = {f: 0 for f in limit}
        async for b in db.stories.find({"autopilot_book": cfg["book_id"], "status": {"$in": ["draft", "scripting"]}},
                                       {"release_format": 1}):
            busy[b.get("release_format") or "video"] = busy.get(b.get("release_format") or "video", 0) + 1
        fmt = await _book_track(cfg, {f for f in limit if busy[f] < limit[f]})
        s = await _adopt_book_story(cfg, fmt) if fmt else None
        if s:
            created = s["_id"]
            sec = int(s.get("target_seconds") or 0)
            _tg(f"📝 Autopilot writing a Bhagwat {'Short (9:16)' if fmt == 'short' else 'video (16:9)'} "
                f"(~{sec // 60} min {sec % 60:02d} s), book order\n{s.get('title_hindi') or ''} / "
                f"{s.get('title_english') or ''}\n{s.get('source') or ''}")
    elif (today_open or backlog) and scripting == 0:
        ch = cfg["channels"][int(datetime.datetime.now(IST).hour) % len(cfg["channels"])]
        topic = await db.autopilot_topics.find_one({"used": False, "channel_key": ch}, sort=[("created_at", 1)])
        if not topic:
            await _plan_topics(cfg, ch)
            topic = await db.autopilot_topics.find_one({"used": False, "channel_key": ch}, sort=[("created_at", 1)])
        if topic:
            length = int(cfg["lengths"][made_today % len(cfg["lengths"])])
            created = await _create_story(cfg, topic, length)
            head = (f"🎬 Autopilot started video {made_today + 1} of {cfg['videos_per_day']} today" if today_open else
                    f"📝 Autopilot writing a backlog script ({waiting + 1} of {cfg['script_backlog']} waiting for the GPU)")
            _tg(f"{head} (~{length // 60} min)\n{topic['topic'][:300]}\nHook: {topic.get('hook', '')[:200]}")
    return {"queued_for_render": queued, "created": created, **st}


async def summary(days_ago: int = 0) -> str:
    """Evening (or on-demand) Telegram summary of the day's autopilot production."""
    st = await status(days_ago)
    t0, t1 = _today_bounds(days_ago)
    lines = []
    async for s in db.stories.find({"autopilot": True, "created_at": {"$gte": t0, "$lt": t1}}).sort("created_at", 1):
        q = (s.get("media") or {}).get("quality") or {}
        icon = {"in_review": "✅", "approved": "✅", "published": "📢", "needs_rework": "⚠️"}.get(s.get("status"), "⏳")
        dur = (s.get("media") or {}).get("duration_sec")
        lines.append(f"{icon} {s.get('title_hindi') or s.get('title_english') or s['_id']} — {s.get('status')}"
                     + (f" · {dur / 60:.1f} min" if dur else f" · target {round((s.get('target_seconds') or 0) / 60, 1)} min")
                     + (f" · quality {q.get('score')}/100" if q else "")
                     + (f" · {str(s.get('stage') or '')[:80]}" if s.get("status") == "needs_rework" else ""))
    text = (f"🌙 Autopilot summary: {st['ready']} of {st['target_videos']} videos ready to post "
            f"({st['ready_min']} min), {st['in_flight']} in progress, {st['rework']} need rework\n" + "\n".join(lines or ["(no videos started)"]))
    if not days_ago:
        from services import daily_publish
        text += "\n" + await daily_publish.summary_line()
        from services import cloud_budget
        b = await cloud_budget.today()
        text += (f"\n☁️ fal clips today: {b.get('clips', 0)} · ${float(b.get('spent_usd') or 0):.2f} of ${cloud_budget.cap_usd():.0f}"
                 + (f" · stopped: {str(b['exhausted'])[:80]} (local GPU)" if b.get("exhausted") else ""))
    _tg(text)
    return text
