"""Credit ledger — the authoritative audit trail for tokens (ported from NyAI).

users.balance is a denormalised fast-access cache; every mutation is atomic
(conditional $inc) and paired with an immutable credit_ledger row. Reservation
/consume/release make video charging transactional and concurrency-safe.
"""
from fastapi import HTTPException
from pymongo import ReturnDocument

from billing_common import SETTINGS, audit, new_id, now_iso
from db import db

# Ledger entry types
SIGNUP_BONUS = "SIGNUP_BONUS"
VIDEO_RESERVE = "VIDEO_RESERVE"
VIDEO_CONSUME = "VIDEO_CONSUME"
VIDEO_REFUND = "VIDEO_REFUND"
VIDEO_PARTIAL_REFUND = "VIDEO_PARTIAL_REFUND"
RECHARGE = "RECHARGE"
COUPON = "COUPON"
ADMIN_ADJUSTMENT = "ADMIN_ADJUSTMENT"
REFUND = "REFUND"

# Key sources a video can be priced at
SOURCE_USER = "user"
SOURCE_PLATFORM = "platform"


async def get_balance(user_id: str) -> int:
    u = await db.users.find_one({"user_id": user_id}, {"balance": 1})
    return int((u or {}).get("balance", 0) or 0)


async def _write_ledger(user_id: str, ltype: str, amount: int, balance_after: int, **refs):
    row = {"id": new_id(), "user_id": user_id, "type": ltype, "amount": int(amount),
           "balance_after": int(balance_after), "created_at": now_iso(),
           "reference": refs.get("reference"),
           "story_id": refs.get("story_id"),
           "payment_id": refs.get("payment_id"),
           "coupon_id": refs.get("coupon_id"),
           "metadata": refs.get("metadata", {})}
    await db.credit_ledger.insert_one(dict(row))
    return row


async def credit(user_id: str, amount: int, ltype: str, **refs) -> dict:
    """Add tokens (amount > 0) atomically and record ledger."""
    amount = int(amount)
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Credit amount must be positive")
    u = await db.users.find_one_and_update(
        {"user_id": user_id}, {"$inc": {"balance": amount}},
        return_document=ReturnDocument.AFTER)
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    bal = int(u.get("balance", 0))
    row = await _write_ledger(user_id, ltype, amount, bal, **refs)
    await audit("TOKENS_CREDITED", user_id=user_id, reference=refs.get("reference"),
                ltype=ltype, amount=amount, balance_after=bal)
    return row


async def debit(user_id: str, amount: int, ltype: str, **refs) -> dict:
    """Remove tokens atomically only if sufficient balance. Raises 402 otherwise."""
    amount = int(amount)
    u = await db.users.find_one_and_update(
        {"user_id": user_id, "balance": {"$gte": amount}},
        {"$inc": {"balance": -amount}}, return_document=ReturnDocument.AFTER)
    if not u:
        cur = await get_balance(user_id)
        raise HTTPException(status_code=402,
                            detail=f"Insufficient tokens. You have {cur}, need {amount}. Recharge your wallet to continue.")
    bal = int(u.get("balance", 0))
    row = await _write_ledger(user_id, ltype, -amount, bal, **refs)
    return row


async def grant_signup_bonus(user_id: str) -> None:
    """Idempotent: grants SIGNUP_BONUS_TOKENS only once per user. The flag flip
    is atomic, so concurrent first logins cannot double-grant."""
    if not user_id or SETTINGS.SIGNUP_BONUS_TOKENS <= 0:
        return
    claimed = await db.users.find_one_and_update(
        {"user_id": user_id, "signup_bonus_granted": {"$ne": True}},
        {"$set": {"signup_bonus_granted": True}})
    if not claimed:
        return
    if await db.credit_ledger.find_one({"user_id": user_id, "type": SIGNUP_BONUS}):
        return
    await credit(user_id, SETTINGS.SIGNUP_BONUS_TOKENS, SIGNUP_BONUS,
                 reference="Welcome bonus")


# ---------------- Video pricing ------------------------------------------
async def key_source(user_id: str) -> str:
    """'user' when the account has at least one provider key saved, else 'platform'."""
    from services import keys
    configured = await keys.configured_for_owner(user_id)
    return SOURCE_USER if any(configured.values()) else SOURCE_PLATFORM


def video_cost(source: str) -> int:
    return SETTINGS.VIDEO_COST_USER_KEY if source == SOURCE_USER else SETTINGS.VIDEO_COST_PLATFORM_KEY


def costs() -> dict:
    return {SOURCE_USER: SETTINGS.VIDEO_COST_USER_KEY,
            SOURCE_PLATFORM: SETTINGS.VIDEO_COST_PLATFORM_KEY}


# ---------------- Video charging (reserve -> consume | release) ----------
async def quote_for(story: dict) -> dict:
    """Itemised token price for rendering this story now (see pricing.video_quote)."""
    import pricing
    from pipeline import clip_engine, pending_clip_scenes
    from services import studio_video

    source = await key_source(story.get("owner_id") or "") if story.get("owner_id") else SOURCE_PLATFORM
    pending = await pending_clip_scenes(story)
    cloud_source = ""
    if clip_engine(story) == "cloud":
        from services import cloud_video, keys
        vault = await keys.load_for_owner(story.get("owner_id") or "") if story.get("owner_id") else {}
        cloud_source = cloud_video.resolve_key(vault)[1]
    return pricing.video_quote(story, source, len(pending), clip_engine(story), studio_video.settings()["res"],
                               cloud_key_source=cloud_source, pending_idx=pending)


async def reserve_for_video(user_id: str, story: dict) -> dict:
    """Debit the quoted cost up front (402 if insufficient) and record a
    reservation that is later consumed (success) or released (failure/cancel)."""
    story_id = story["_id"]
    q = await quote_for(story)
    source, amount = q["key_source"], q["total"]
    row = await debit(user_id, amount, VIDEO_RESERVE, story_id=story_id,
                      reference="Reserved for video", metadata={"key_source": source, "quote": q["lines"]})
    res = {"id": row["id"], "user_id": user_id, "story_id": story_id, "amount": amount,
           "key_source": source, "per_clip": q["per_clip"], "clips": q["clips"], "lines": q["lines"],
           "extras": q.get("extras") or {},
           "status": "RESERVED", "created_at": now_iso()}
    await db.video_reservations.insert_one(dict(res))
    await audit("TOKENS_RESERVED", user_id=user_id, reference=story_id, amount=amount,
                key_source=source)
    return res


async def _settle(reservation_id: str, status: str):
    """Atomically move a reservation out of RESERVED; None if already settled."""
    if not reservation_id:
        return None
    return await db.video_reservations.find_one_and_update(
        {"id": reservation_id, "status": "RESERVED"},
        {"$set": {"status": status, "settled_at": now_iso()}})


async def consume_reservation(reservation_id: str, job_id: str = "") -> None:
    """Mark reserved tokens as consumed (accounting only; tokens already debited), then refund
    every charged AI clip scene that fell back to a still during this job."""
    res = await _settle(reservation_id, "CONSUMED")
    if not res:
        return
    bal = await get_balance(res["user_id"])
    await _write_ledger(res["user_id"], VIDEO_CONSUME, 0, bal,
                        story_id=res.get("story_id"),
                        reference=f"Consumed {res['amount']} tokens",
                        metadata={"reservation_id": res["id"], "tokens": res["amount"],
                                  "key_source": res.get("key_source")})
    await audit("TOKENS_CONSUMED", user_id=res["user_id"],
                reference=res.get("story_id"), amount=res["amount"])
    await _refund_fallback_clips(res, job_id)


async def _refund_fallback_clips(res: dict, job_id: str):
    per, charged = int(res.get("per_clip") or 0), int(res.get("clips") or 0)
    if per <= 0 or charged <= 0 or not job_id:
        return
    story = await db.stories.find_one({"_id": res.get("story_id")}, {"media.clip_report": 1})
    report = ((story or {}).get("media") or {}).get("clip_report") or {}
    fell = sorted(int(r["index"]) + 1 for r in report.values()
                  if r.get("job_id") == job_id and r.get("status") != "animated")
    n = min(len(fell), charged)
    if n:
        await credit(res["user_id"], n * per, VIDEO_PARTIAL_REFUND, story_id=res.get("story_id"),
                     reference=f"Refund: {n} clip scene(s) fell back to stills (scene {', '.join(map(str, fell[:n]))})",
                     metadata={"reservation_id": res["id"], "scenes": fell[:n]})
    # surcharges (motion transfer / lip-sync) of scenes where that feature did not end up in the video
    extras = res.get("extras") or {}
    mine = [r for r in report.values() if r.get("job_id") == job_id]
    back = sum(int(extras.get("motion_transfer") or 0) for r in mine if r.get("motion_transfer") and r.get("status") != "animated")
    back += sum(int(extras.get("lipsync") or 0) for r in mine if r.get("lipsync_requested") and r.get("lipsync") != "done")
    if back:
        await credit(res["user_id"], back, VIDEO_PARTIAL_REFUND, story_id=res.get("story_id"),
                     reference="Refund: motion-transfer / lip-sync extras not delivered",
                     metadata={"reservation_id": res["id"]})


async def release_reservation(reservation_id: str, reason: str = "video failed") -> None:
    """Refund a reservation back to the user (render failed or was cancelled)."""
    res = await _settle(reservation_id, "RELEASED")
    if not res:
        return
    await credit(res["user_id"], res["amount"], VIDEO_REFUND,
                 story_id=res.get("story_id"), reference=f"Auto-refund: {reason}")
    await audit("TOKENS_REFUNDED", user_id=res["user_id"],
                reference=res.get("story_id"), amount=res["amount"], reason=reason)


async def list_ledger(user_id: str, limit: int = 100) -> list:
    rows = await db.credit_ledger.find({"user_id": user_id}).sort("created_at", -1).to_list(limit)
    for r in rows:
        r.pop("_id", None)
    return rows
