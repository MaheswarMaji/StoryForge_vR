"""Shared infrastructure for the wallet / payments layer (ported from NyAI's
common.py): business settings, current-user dependency, audit log, helpers.

StoryForge accounts are keyed by the string ``user_id`` field (Google sign-in),
so every wallet query here uses {"user_id": ...} rather than an ObjectId.
"""
import logging
import os
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, Request

from auth import _token_from, _utc, is_admin_email
from db import db

logger = logging.getLogger("storyforge.billing")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


# ---------------- Business configuration (all overridable via env) --------
class Settings:
    SIGNUP_BONUS_TOKENS = int(os.environ.get("SIGNUP_BONUS_TOKENS", "50"))
    # Per-video cost by key source: the owner's own provider keys vs platform.
    VIDEO_COST_USER_KEY = int(os.environ.get("VIDEO_COST_USER_KEY", "25"))
    VIDEO_COST_PLATFORM_KEY = int(os.environ.get("VIDEO_COST_PLATFORM_KEY", "50"))
    # Cost-based pricing (tokens). Base = the VIDEO_COST_* above for slide / storyboard / clip videos.
    VIDEO_COST_STOCK = int(os.environ.get("VIDEO_COST_STOCK", "10"))              # stock footage: no generation at all
    VIDEO_COST_LANGUAGE = int(os.environ.get("VIDEO_COST_LANGUAGE", "15"))        # language version reusing visuals
    PARALLAX_EXTRA = int(os.environ.get("VIDEO_COST_PARALLAX_EXTRA", "10"))      # CPU living stills
    MOTION_TRANSFER_EXTRA = int(os.environ.get("VIDEO_COST_MOTION_TRANSFER_EXTRA", "25"))  # per scene, Wan Animate ~25 GPU-min
    LIPSYNC_EXTRA = int(os.environ.get("VIDEO_COST_LIPSYNC_EXTRA", "10"))        # per talking scene, LatentSync ~5 GPU-min
    CLONE_VOICE_EXTRA = int(os.environ.get("VIDEO_COST_CLONE_VOICE_EXTRA", "10"))
    CLIP_COST_STUDIO = int(os.environ.get("CLIP_COST_PER_SCENE_STUDIO", "15"))   # ~20 GPU-min per scene
    CLIP_COST_STUDIO_720 = int(os.environ.get("CLIP_COST_PER_SCENE_STUDIO_720", "35"))
    CLIP_COST_VEO = int(os.environ.get("CLIP_COST_PER_SCENE_VEO", "5"))          # owner's own Gemini key pays Google
    # Cloud clips (fal.ai) on the platform key: tokens per second of video, by model; own FAL_KEY: flat per scene
    CLOUD_TOKENS_PER_SEC = {m: int(os.environ.get(f"CLOUD_CLIP_TOKENS_PER_SEC_{m.upper()}", d))
                            for m, d in (("minimax_h3", "7"), ("wan3", "12"), ("kling3", "14"), ("seedance25", "55"))}
    CLOUD_OWN_KEY_PER_SCENE = int(os.environ.get("CLIP_COST_PER_SCENE_CLOUD_OWN_KEY", "5"))
    # Usage-credit pricing is the final amount charged to the customer.
    # Tax must not be added or represented unless the merchant is registered
    # and the invoicing flow has been reviewed for compliance.
    TOKEN_PRICE_INR = float(os.environ.get("TOKEN_PRICE_INR", "1.0"))
    # recharge bonus tiers: (min_inr, bonus_fraction) checked high->low
    BONUS_TIERS = [(10000, 0.15), (5000, 0.10), (1000, 0.05)]


SETTINGS = Settings()


async def get_current_user(request: Request) -> dict:
    """Signed-in account from the session cookie / bearer token. 401 otherwise."""
    token = _token_from(request)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    sess = await db.user_sessions.find_one({"session_token": token}, {"_id": 0})
    if not sess or _utc(sess.get("expires_at")) < datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="Session expired — sign in again")
    user = await db.users.find_one({"user_id": sess["user_id"]}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    user["is_admin"] = user.get("role") == "admin" or is_admin_email(user.get("email"))
    return user


async def require_admin(request: Request) -> dict:
    user = await get_current_user(request)
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Insufficient privileges")
    return user


async def audit(event: str, user_id: str = None, request: Request = None,
                reference: str = None, **metadata) -> None:
    ip = None
    if request is not None:
        ip = request.headers.get("x-forwarded-for") or (request.client.host if request.client else None)
    try:
        await db.audit_log.insert_one({
            "id": new_id(), "ts": now_iso(), "event": event,
            "user_id": user_id, "ip": ip, "reference": reference,
            "metadata": metadata or {},
        })
    except Exception as e:  # audit must never break the request
        logger.error(f"audit failed: {e}")


async def ensure_indexes() -> None:
    await db.payments.create_index("payment_id", unique=True)
    await db.payments.create_index("gateway_order_id")
    await db.payments.create_index("gateway_payment_id")
    await db.webhook_events.create_index("event_id", unique=True)
    await db.credit_ledger.create_index([("user_id", 1), ("created_at", -1)])
    await db.credit_ledger.create_index("type")
    await db.video_reservations.create_index("id", unique=True)
    await db.audit_log.create_index([("ts", -1)])
    await db.coupons.create_index("code", unique=True)
