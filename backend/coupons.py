"""Configurable coupon / promotion engine with basic abuse controls.
Admins create coupons; users apply them at recharge to earn bonus tokens.
"""
import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from typing import Optional

from billing_common import now_iso, new_id, require_admin, get_current_user, audit, logger
from db import db
import credits

router = APIRouter(prefix="/api/coupons")


class CouponInput(BaseModel):
    code: str
    discount_type: str = "bonus_percent"          # bonus_percent | bonus_per_rupee | bonus_tokens
    value: float = 0.0                            # percent, tokens/rupee, or flat tokens
    minimum_payment: float = 0.0
    maximum_bonus: int = 100000
    start_date: Optional[str] = None
    expiry_date: Optional[str] = None
    max_total_redemptions: int = 0                # 0 = unlimited
    max_user_redemptions: int = 1
    new_users_only: bool = False
    active: bool = True


def _bonus(coupon: dict, amount_inr: float, base_tokens: int) -> int:
    dt = coupon.get("discount_type")
    val = float(coupon.get("value", 0))
    if dt == "bonus_percent":
        b = int(base_tokens * val / 100.0)
    elif dt == "bonus_per_rupee":
        b = int(amount_inr * val)
    else:  # bonus_tokens (flat)
        b = int(val)
    return max(0, min(b, int(coupon.get("maximum_bonus", 100000))))


async def validate(code: str, user: dict, amount_inr: float, base_tokens: int) -> dict:
    """Return {ok, coupon, bonus_tokens, reason}."""
    if not code:
        return {"ok": False, "reason": "No coupon", "bonus_tokens": 0}
    c = await db.coupons.find_one({"code": code.strip().upper()})
    now = now_iso()
    if not c and code.strip().upper() in WALLET_COUPONS:
        return {"ok": False, "reason": "This is a wallet coupon. Use \"Redeem\" instead of applying it to a recharge.",
                "bonus_tokens": 0}
    if not c or not c.get("active"):
        return {"ok": False, "reason": "Invalid or inactive coupon", "bonus_tokens": 0}
    if c.get("start_date") and now < c["start_date"]:
        return {"ok": False, "reason": "Coupon not yet active", "bonus_tokens": 0}
    if c.get("expiry_date") and now > c["expiry_date"]:
        return {"ok": False, "reason": "Coupon expired", "bonus_tokens": 0}
    if amount_inr < float(c.get("minimum_payment", 0)):
        return {"ok": False, "reason": f"Minimum payment INR {c['minimum_payment']}", "bonus_tokens": 0}
    total = int(c.get("redemptions", 0))
    if c.get("max_total_redemptions", 0) and total >= c["max_total_redemptions"]:
        return {"ok": False, "reason": "Coupon fully redeemed", "bonus_tokens": 0}
    used = await db.coupon_redemptions.count_documents({"coupon_code": c["code"], "user_id": user["user_id"]})
    if used >= int(c.get("max_user_redemptions", 1)):
        return {"ok": False, "reason": "Coupon already used", "bonus_tokens": 0}
    if c.get("new_users_only"):
        prior = await db.payments.count_documents({"user_id": user["user_id"], "status": "CAPTURED"})
        if prior > 0:
            return {"ok": False, "reason": "Coupon for new users only", "bonus_tokens": 0}
    bonus = _bonus(c, amount_inr, base_tokens)
    return {"ok": True, "coupon": c, "bonus_tokens": bonus, "reason": "Applied"}


async def record_redemption(coupon: dict, user_id: str, payment_id: str):
    await db.coupon_redemptions.insert_one({
        "id": new_id(), "coupon_code": coupon["code"], "user_id": user_id,
        "payment_id": payment_id, "created_at": now_iso()})
    await db.coupons.update_one({"code": coupon["code"]}, {"$inc": {"redemptions": 1}})


@router.get("/preview")
async def preview(code: str, amount_inr: float, user: dict = Depends(get_current_user)):
    import pricing
    q = pricing.quote(amount_inr)
    v = await validate(code, user, amount_inr, q["base_tokens"])
    return {"ok": v["ok"], "reason": v["reason"], "bonus_tokens": v["bonus_tokens"]}


@router.post("")
async def create_coupon(body: CouponInput, admin: dict = Depends(require_admin)):
    code = body.code.strip().upper()
    if await db.coupons.find_one({"code": code}):
        raise HTTPException(status_code=400, detail="Coupon code exists")
    doc = body.model_dump()
    doc.update({"id": new_id(), "code": code, "redemptions": 0, "created_at": now_iso()})
    await db.coupons.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.get("")
async def list_coupons(admin: dict = Depends(require_admin)):
    rows = await db.coupons.find().sort("created_at", -1).to_list(200)
    for r in rows:
        r.pop("_id", None)
    return rows


# ---------------- Wallet coupons (credit tokens without a payment) ----------------
# Configured in .env, not the database:
#   WALLET_COUPONS=CODE:TOKENS:MAX_USERS:START:LAST_VALID_DAY[,...]
# Dates are YYYY-MM-DD in IST and inclusive. Each user may redeem a code once;
# at most MAX_USERS users may redeem it in total.
IST = timezone(timedelta(hours=5, minutes=30))


def _parse_wallet_coupons(raw: str) -> dict:
    out = {}
    for entry in (raw or "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            code, tokens, cap, start, last = [p.strip() for p in entry.split(":")]
            out[code.upper()] = {
                "code": code.upper(), "tokens": int(tokens), "max_users": int(cap),
                "starts_at": datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=IST),
                "ends_at": datetime.strptime(last, "%Y-%m-%d").replace(tzinfo=IST) + timedelta(days=1),
            }
        except ValueError:
            logger.error(f"Ignoring malformed WALLET_COUPONS entry: {entry!r}")
    return out


WALLET_COUPONS = _parse_wallet_coupons(os.environ.get("WALLET_COUPONS", ""))
_indexes_ready = False


async def _ensure_wallet_coupon_indexes():
    global _indexes_ready
    if not _indexes_ready:
        await db.wallet_coupon_redemptions.create_index([("code", 1), ("user_id", 1)], unique=True)
        await db.wallet_coupon_counters.create_index("code", unique=True)
        _indexes_ready = True


class RedeemInput(BaseModel):
    code: str


@router.post("/redeem")
async def redeem(body: RedeemInput, user: dict = Depends(get_current_user)):
    code = (body.code or "").strip().upper()
    c = WALLET_COUPONS.get(code)
    if not c:
        raise HTTPException(status_code=404, detail="Invalid coupon code")
    now = datetime.now(timezone.utc)
    if now < c["starts_at"]:
        raise HTTPException(status_code=400, detail="This coupon is not active yet")
    if now >= c["ends_at"]:
        raise HTTPException(status_code=400, detail="This coupon has expired")
    await _ensure_wallet_coupon_indexes()
    uid = user["user_id"]
    if await db.wallet_coupon_redemptions.find_one({"code": code, "user_id": uid}):
        raise HTTPException(status_code=409, detail="You have already used this coupon")

    # Claim one of the MAX_USERS slots atomically.
    await db.wallet_coupon_counters.update_one({"code": code}, {"$setOnInsert": {"used": 0}}, upsert=True)
    slot = await db.wallet_coupon_counters.find_one_and_update(
        {"code": code, "used": {"$lt": c["max_users"]}}, {"$inc": {"used": 1}},
        return_document=ReturnDocument.AFTER)
    if not slot:
        raise HTTPException(status_code=410, detail="This coupon has been fully redeemed")
    try:
        await db.wallet_coupon_redemptions.insert_one(
            {"id": new_id(), "code": code, "user_id": uid, "tokens": c["tokens"], "created_at": now_iso()})
    except DuplicateKeyError:  # parallel request by the same user won the race
        await db.wallet_coupon_counters.update_one({"code": code}, {"$inc": {"used": -1}})
        raise HTTPException(status_code=409, detail="You have already used this coupon")
    try:
        row = await credits.credit(uid, c["tokens"], credits.COUPON, coupon_id=code,
                                   reference=f"Coupon {code}")
    except Exception:
        await db.wallet_coupon_redemptions.delete_one({"code": code, "user_id": uid})
        await db.wallet_coupon_counters.update_one({"code": code}, {"$inc": {"used": -1}})
        raise
    await audit("COUPON_REDEEMED", user_id=uid, reference=code, tokens=c["tokens"])
    return {"ok": True, "code": code, "tokens": c["tokens"], "balance": row["balance_after"]}
