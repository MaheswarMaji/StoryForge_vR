"""Autopilot: daily production toward a target of ready-to-post minutes (owner goal 2026-10-21: "daily 10 min of good
quality, ready to post, viral type videos, tested and QCed at every aspect").

tick() (timer storyforge-autopilot, every 20 min):
  1. autopilot stories with a finished script → queued for render (while fewer than MAX_BACKLOG renders are in flight)
  2. if today's (IST) ready + in-flight minutes are below the target and the backlog allows → one new story from the
     topic queue (topics planned by the director model: viral angle, no repeats of recent titles)
Every video goes through the full built-in quality system (script gates, director, character/narration QC, final gate,
auto-repair). "Ready to post" = status in_review with a passing quality gate; publishing stays a human approval.
Load: at most MAX_BACKLOG renders in flight; clip coverage "mix" (key scenes animated) keeps one video at ~1-1.5 GPU-h.
"""
import datetime
import json
import uuid
from datetime import timedelta, timezone

from db import db
from models import utcnow

IST = timezone(timedelta(hours=5, minutes=30))
# caste/community slurs that must never appear in a planned topic or hook (Hindi + romanised)
import re as _re
SLURS = _re.compile(r"चमार|भंगी|चूहड़ा|डोम\b|कंजर|chamar|bhangi|chuhra|kanjar|untouchable|अछूत|नीच जात", _re.I)
DEFAULTS = {"enabled": True, "daily_minutes": 10.0, "channels": ["vt-mythology_moral"], "length_seconds": 210,
            "mode": "clip", "clip_coverage": "mix", "art_style": "painterly_cinematic", "multishot": "key",
            "template": "puranic_legend", "max_backlog": 2}


async def settings() -> dict:
    doc = (await db.settings.find_one({"key": "autopilot"})) or {}
    return {**DEFAULTS, **{k: v for k, v in doc.items() if k in DEFAULTS}}


def _today_bounds(days_ago: int = 0):
    now = datetime.datetime.now(IST) - timedelta(days=days_ago)
    t0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return t0.astimezone(timezone.utc), (t0 + timedelta(days=1)).astimezone(timezone.utc)


async def status(days_ago: int = 0) -> dict:
    cfg = await settings()
    t0, t1 = _today_bounds(days_ago)
    today = [s async for s in db.stories.find({"autopilot": True, "created_at": {"$gte": t0, "$lt": t1}},
                                              {"status": 1, "media.duration_sec": 1, "media.quality.ok": 1, "target_seconds": 1})]
    ready = [s for s in today if s.get("status") in ("in_review", "approved", "published")
             and ((s.get("media") or {}).get("quality") or {}).get("ok")]
    inflight = [s for s in today if s.get("status") in ("draft", "scripting", "script_ready", "rendering")]
    failed = [s for s in today if s.get("status") == "needs_rework"]
    ready_min = sum(((s.get("media") or {}).get("duration_sec") or 0) for s in ready) / 60
    planned_min = ready_min + sum((s.get("target_seconds") or cfg["length_seconds"]) for s in inflight) / 60
    rendering = await db.jobs.count_documents({"type": {"$in": ["produce", "auto_repair"]}, "status": {"$in": ["queued", "running"]}})
    return {"enabled": cfg["enabled"], "target_min": cfg["daily_minutes"], "ready_min": round(ready_min, 1),
            "planned_min": round(planned_min, 1), "ready": len(ready), "in_flight": len(inflight), "rework": len(failed),
            "renders_in_queue": rendering, "topics_queued": await db.autopilot_topics.count_documents({"used": False})}


async def _plan_topics(cfg: dict, channel_key: str) -> int:
    """Director model proposes topics with a viral angle, avoiding recent titles."""
    from services import director
    recent = [s.get("title_english") or s.get("title_hindi") async for s in
              db.stories.find({}, {"title_english": 1, "title_hindi": 1}).sort("created_at", -1).limit(80)]
    used = [t["topic"] async for t in db.autopilot_topics.find({}, {"topic": 1}).sort("created_at", -1).limit(200)]
    ch = await db.channels.find_one({"key": channel_key}) or {}
    prompt = (f"Channel: {ch.get('name') or channel_key} ({ch.get('language', 'hi')}), audience: {ch.get('description', '')}.\n"
              f"Already made or planned (never repeat these stories): {json.dumps((recent + used)[:150], ensure_ascii=False)}\n\n"
              "Propose 8 NEW story topics for 90-second vertical Shorts that can go viral: a lesser-known but authentic "
              "episode from the Puranas, Ramayana, Mahabharata or Indian folk tradition, each with a surprising hook, a "
              "clear conflict and a visual climax. For each: \"topic\" (the episode, with the main characters by name and "
              "the key events in 2-3 sentences, faithful to the source) and \"hook\" (the opening question or shock line). "
              "Respectful to every community: never use caste names as insults, slurs or derogatory words for any group, "
              "and avoid topics that demean a caste, religion or community. "
              "Return ONLY JSON: {\"topics\": [{\"topic\": \"\", \"hook\": \"\"}]}")
    data = await director.ask(prompt)
    n = 0
    for t in (data.get("topics") or [])[:8]:
        topic = str(t.get("topic") or "").strip()
        if len(topic) < 30 or SLURS.search(f"{topic} {t.get('hook', '')}"):
            continue  # too thin, or contains a slur — never planned
        await db.autopilot_topics.insert_one({"_id": uuid.uuid4().hex[:16], "channel_key": channel_key, "topic": topic,
                                              "hook": str(t.get("hook") or "")[:300], "used": False, "created_at": utcnow()})
        n += 1
    return n


async def _create_story(cfg: dict, topic: dict) -> str:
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
                "title": "", "source_text": prompt, "channel_key": topic["channel_key"], "length_seconds": cfg["length_seconds"],
                "mode": cfg["mode"], "clip_coverage": cfg["clip_coverage"], "clip_engine": "studio", "template": cfg["template"],
                "render": {"art_style": cfg["art_style"], "multishot": cfg["multishot"], "sfx": "auto", "motion": "parallax",
                           "transition": "dissolve", "finish": "cinematic"}})
            r.raise_for_status()
            sid = r.json()["story_id"]
    finally:
        await db.user_sessions.delete_many({"session_token": token})
    await db.stories.update_one({"_id": sid}, {"$set": {"autopilot": True, "autopilot_topic": topic["_id"]}})
    await db.autopilot_topics.update_one({"_id": topic["_id"]}, {"$set": {"used": True, "story_id": sid, "used_at": utcnow()}})
    return sid


async def tick() -> dict:
    from job_queue import enqueue
    cfg = await settings()
    if not cfg["enabled"]:
        return {"reason": "autopilot disabled"}
    queued = []
    rendering = await db.jobs.count_documents({"type": {"$in": ["produce", "auto_repair"]}, "status": {"$in": ["queued", "running"]}})
    async for s in db.stories.find({"autopilot": True, "status": "script_ready"}).sort("created_at", 1):
        if (s.get("target_seconds") or 0) < cfg["length_seconds"] - 30 and not s.get("autopilot_rescripted"):
            # written for an older, shorter length setting (owner 2026-10-21: 3-4 min) — rewrite once before rendering
            await db.stories.update_one({"_id": s["_id"]}, {"$set": {"target_seconds": cfg["length_seconds"], "status": "draft",
                                                                     "autopilot_rescripted": True, "script": {}}})
            await enqueue("script", s["_id"], f"Autopilot re-script ({cfg['length_seconds']} s)")
            continue
        if rendering >= cfg["max_backlog"]:
            break
        await db.stories.update_one({"_id": s["_id"]}, {"$set": {"status": "rendering", "stage": "Queued (autopilot)", "error": ""}})
        if await enqueue("produce", s["_id"], f"Autopilot: {s.get('title_english') or s['_id']}"):
            queued.append(s["_id"])
            rendering += 1
    st = await status()
    created = None
    scripting = await db.stories.count_documents({"autopilot": True, "status": {"$in": ["draft", "scripting", "script_ready"]}})
    t0, t1 = _today_bounds()
    made_today = await db.stories.count_documents({"autopilot": True, "created_at": {"$gte": t0, "$lt": t1}})
    cap = 2 * max(1, round(cfg["daily_minutes"] * 60 / max(30, cfg["length_seconds"])))  # never more than 2x the plan
    if st["planned_min"] < cfg["daily_minutes"] and rendering < cfg["max_backlog"] and scripting == 0 and made_today < cap:
        ch = cfg["channels"][int(datetime.datetime.now(IST).hour) % len(cfg["channels"])]
        topic = await db.autopilot_topics.find_one({"used": False, "channel_key": ch}, sort=[("created_at", 1)])
        if not topic:
            await _plan_topics(cfg, ch)
            topic = await db.autopilot_topics.find_one({"used": False, "channel_key": ch}, sort=[("created_at", 1)])
        if topic:
            created = await _create_story(cfg, topic)
    return {"queued_for_render": queued, "created": created, **st}
