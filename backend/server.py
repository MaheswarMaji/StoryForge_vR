import asyncio
import logging
logging.getLogger("httpx").setLevel(logging.WARNING)
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, APIRouter, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

load_dotenv(Path(__file__).parent / ".env")

from db import db
from routes import router
from auth import (auth_router, auth_required, media_signature_ok, optional_user_id,
                  session_access, verify_auth)
from admin import admin_router
import billing_admin
import billing_common
import coupons as coupons_module
import payments as payments_module
import wallet as wallet_module
from services.ocr import MEDIA_ROOT
import job_queue
import tasks as tasks_mod


async def caller_keys(request: Request):
    """Per-request dependency: loads the signed-in account's key vault into
    the async context so that services/keys.get() returns only that account's
    credentials — never another user's keys."""
    from services import keys, social, social_accounts
    uid = getattr(request.state, "user_id", None) or await optional_user_id(request)
    # Unauthenticated request: empty contexts (no env bleed for provider keys / channels)
    token = keys.set_active(await keys.load_for_owner(uid) if uid else {})
    social_token = await social_accounts.bind_owner(uid) if uid else social.bind({})
    try:
        yield
    finally:
        keys.reset(token)
        social.unbind(social_token)


app = FastAPI(
    title="StoryForge API",
    version="1.0",
    dependencies=[Depends(verify_auth), Depends(caller_keys)],
)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def media_gate(request: Request, call_next):
    """Static media bypasses route dependencies, so enforce login + allowlist here.
    Expiring signed links (Instagram publishing) are let through without a session."""
    path = request.url.path
    if auth_required() and path.startswith("/api/media/"):
        q = request.query_params
        if not media_signature_ok(path, q.get("exp"), q.get("sig")):
            _, err = await session_access(request)
            if err:
                return JSONResponse({"detail": err[1]}, status_code=err[0])
    return await call_next(request)


api_router = APIRouter(prefix='/api')
from routers.engines import router as engine_router
api_router.include_router(engine_router)
from routers.features import router as features_router
app.include_router(features_router)
from routers.characters import router as characters_router
app.include_router(characters_router)
from routers.assets import router as assets_router
app.include_router(assets_router)
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(wallet_module.router)
app.include_router(payments_module.router)
app.include_router(coupons_module.router)
app.include_router(billing_admin.router)
MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
app.mount("/api/media", StaticFiles(directory=str(MEDIA_ROOT)), name="media")

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("storyforge")

CHANNEL_SEEDS = [
    {
        "key": "mythology", "name": "Mythic Shorts — Dramatic",
        "description": "Puranas, Bhagwat, Ramayana & Mahabharata retellings. Warm authoritative male narration, devotional-to-epic music.",
        "language": "hi", "tone": "Warm, authoritative, dramatic storytelling with dramatic pauses",
        "voice": "kokoro:hm_omega", "voice_speed": 0.95, "music_mood": "devotional", "music_volume": 0.16,
        "safety_level": "general", "is_kids": False,
        "style_prefix": "Indian miniature painting style with gold leaf details, deep indigo and saffron palette, cinematic 4K, dramatic temple lighting",
        "cta_text": "Follow for more legendary tales from the Puranas",
    },
    {
        "key": "folk_ghost", "name": "Folk Tales — Whimsical",
        "description": "Thakurmar Jhuli & Bengali/Indian folk and ghost lore for kids. Playful narrator, gentle spooks, kind morals.",
        "language": "bn", "tone": "Friendly, playful, animated grandmother-style narration for kids",
        "voice": "local:auto", "voice_speed": 1.0, "music_mood": "moral", "music_volume": 0.14,
        "safety_level": "strict_kids", "is_kids": True,
        "style_prefix": "Whimsical storybook illustration, soft pastel palette with glowing lanterns, rounded friendly shapes, gentle magical night atmosphere",
        "cta_text": "Subscribe for more bedtime folk tales",
    },
    {
        "key": "public_interest", "name": "Public Interest — News Explained",
        "description": "Daily factual Shorts on climate, disasters, science & tech, institutional reports, economy and public health. Every video passes an independent policy agent + human review before publishing.",
        "language": "en", "tone": "Crisp, factual, engaging news-explainer — neutral and authoritative",
        "voice": "kokoro:am_adam", "voice_speed": 1.05, "music_mood": "suspense", "music_volume": 0.10,
        "safety_level": "news", "is_kids": False,
        "style_prefix": "Clean broadcast news style, modern flat infographic aesthetic, deep navy and white with a single accent color, professional studio lighting",
        "cta_text": "Follow for daily public-interest briefings",
    },
]


async def seed_channels():
    from bson import ObjectId
    for seed in CHANNEL_SEEDS:
        existing = await db.channels.find_one({"key": seed["key"]})
        if not existing:
            await db.channels.insert_one({"_id": str(ObjectId()), **seed})
        else:
            if isinstance(existing["_id"], ObjectId):
                doc = dict(existing)
                doc["_id"] = str(existing["_id"])
                await db.channels.delete_one({"key": seed["key"]})
                await db.channels.insert_one(doc)


@app.on_event("startup")
async def startup():
    # Local-only run: heavy CPU work (kokoro/xtts synthesis, ffmpeg via asyncio.to_thread)
    # otherwise shares Python's default executor, capped at min(32, cores+4). Raise it so a
    # 64-core box can actually run that much work in parallel; tune via THREAD_POOL_WORKERS.
    from concurrent.futures import ThreadPoolExecutor
    pool_size = int(os.environ.get("THREAD_POOL_WORKERS", str(min(48, (os.cpu_count() or 8) * 2))))
    asyncio.get_event_loop().set_default_executor(ThreadPoolExecutor(max_workers=pool_size))
    print(f"[startup] default executor sized to {pool_size} threads", flush=True)
    await seed_channels()
    await _seed_billing()
    await _load_key_vault()
    await _seed_video_type_channels()
    from services.tts_defaults import migrate_channel_defaults
    await migrate_channel_defaults(db)
    tasks_mod.register_all()
    asyncio.create_task(_delayed_workers())


async def _seed_billing():
    await billing_common.ensure_indexes()
    # Expired YouTube connect attempts clean themselves up.
    await db.oauth_states.create_index("expires_at", expireAfterSeconds=0)
    # Seed a demo coupon (idempotent) — same as NyAI
    if not await db.coupons.find_one({"code": "WELCOME10"}):
        await db.coupons.insert_one({
            "id": billing_common.new_id(), "code": "WELCOME10", "discount_type": "bonus_percent",
            "value": 10.0, "minimum_payment": 100.0, "maximum_bonus": 5000,
            "start_date": None, "expiry_date": None, "max_total_redemptions": 0,
            "max_user_redemptions": 1, "new_users_only": True, "active": True,
            "redemptions": 0, "created_at": billing_common.now_iso()})
    print(f"[startup] payments gateway mode: {payments_module.public_config()['gateway_mode']}", flush=True)
    try:  # shared standard characters (archetypes, deities) for every account's stories
        from services import character_library
        n = await character_library.seed_standard()
        if n:
            print(f"[startup] seeded {n} standard characters", flush=True)
    except Exception as e:
        print(f"[startup] standard characters not seeded: {str(e)[:160]}", flush=True)


async def _load_key_vault():
    doc = await db.settings.find_one({"key": "queue"})
    if doc and doc.get("paused"):
        job_queue.QUEUE_PAUSED["paused"] = True
        print("[startup] queue was paused before restart — staying paused", flush=True)
    doc = await db.settings.find_one({"key": "api_keys"})
    n = 0
    for k, v in (doc or {}).get("values", {}).items():
        from routes import ALLOWED_VAULT_KEYS
        if k in ALLOWED_VAULT_KEYS:
            # Explicit vault values (including cleared keys) override stale environment defaults.
            os.environ[k] = str(v).strip()
            n += 1
    if n:
        print(f"[startup] loaded {n} API keys from settings vault", flush=True)


async def _seed_video_type_channels():
    from services.video_types import VIDEO_TYPES
    for vtype, cfg in VIDEO_TYPES.items():
        key = f"vt-{vtype}"
        if not await db.channels.find_one({"key": key}):
            from models import Channel
            doc = Channel(key=key, name=cfg["name"],
                          description=f"{cfg['name']} ({cfg['audience']}) — voice & music auto-selected",
                          language=cfg["language"], tone=cfg["tone"], voice=cfg["voice"],
                          music_mood=cfg["music_mood"], music_volume=cfg["music_volume"],
                          safety_level=cfg["safety_level"], is_kids=cfg["is_kids"],
                          style_prefix=cfg["style_prefix"], cta_text=cfg["cta_text"],
                          mode="slide", video_type=vtype)
            await db.channels.insert_one(doc.to_mongo())
            print(f"[startup] seeded channel {key}", flush=True)


async def _delayed_workers():
    await job_queue.start_workers()
    log.info("job queue workers started")
    # engagement defaults to every 6 hours — adjustable live in Settings (db.settings.scheduler)
    asyncio.create_task(_periodic("engagement", 6.0, _engagement_ready))
    asyncio.create_task(_periodic("news", 6 * 3600 / 3600, _news_ready))


async def _scheduler_interval(job_type: str, default: float) -> float:
    doc = await db.settings.find_one({"key": "scheduler"})
    if job_type == "engagement":
        hours = (doc or {}).get("engagement_hours", default)
        try:
            hours = float(hours)
        except (TypeError, ValueError):
            hours = default
        return max(0.25, min(72.0, hours)) * 3600
    return default * 3600


async def _news_ready():
    # owner 2026-11-12: "news segment we may pause until resume again" — settings.scheduler.news_paused
    doc = await db.settings.find_one({"key": "scheduler"}) or {}
    return not doc.get("news_paused")


async def _engagement_ready():
    from services import social_accounts
    return bool(await social_accounts.connected_owners())


async def _periodic(job_type: str, default_hours: float, ready):
    from job_queue import enqueue
    await asyncio.sleep(30)
    while True:
        try:
            interval = await _scheduler_interval(job_type, default_hours)
            if await ready() if asyncio.iscoroutinefunction(ready) else ready():
                await enqueue(job_type, "system", f"Scheduled {job_type}")
            await asyncio.sleep(interval)
        except Exception as e:
            log.warning("periodic %s failed: %s", job_type, e)
            await asyncio.sleep(300)


@app.on_event("shutdown")
async def shutdown():
    db.client.close()


# The imported router already carries /api. Fold it in before the final include.
for route in router.routes:
    api_router.routes.append(route)
app.include_router(api_router)
