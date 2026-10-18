"""Razorpay payments backed by the StoryForge usage-credit ledger (ported from NyAI).

Payments are disabled by default. Real checkout requires an explicit feature
flag, a complete Razorpay key pair, a webhook secret, and the Razorpay SDK.
Mock payments are available only when explicitly enabled for local development.
Credits are issued only after a captured payment is verified server-side.
"""
import asyncio
import hashlib
import hmac
import json
import math
import os
import time
from typing import Optional

import requests

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from billing_common import audit, get_current_user, logger, new_id, now_iso
from db import db
import coupons
import credits
import pricing

try:
    import razorpay
except Exception:
    razorpay = None

router = APIRouter(prefix="/api/payments")


def _env_true(name: str, default: str = "false") -> bool:
    return os.environ.get(name, default).strip().lower() == "true"


KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "").strip()
KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "").strip()
WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "").strip()
PAYMENTS_ENABLED = _env_true("PAYMENTS_ENABLED")
PAYMENTS_MOCK = _env_true("PAYMENTS_MOCK")

_has_key_pair = bool(KEY_ID and KEY_SECRET)
_has_any_gateway_secret = bool(KEY_ID or KEY_SECRET or WEBHOOK_SECRET)


class _TimeoutSession(requests.Session):
    """The Razorpay SDK sets no timeout; a silently dropped keep-alive connection
    would otherwise block its worker thread forever."""
    def request(self, *args, **kwargs):
        kwargs.setdefault("timeout", (5, 20))  # (connect, read) seconds
        return super().request(*args, **kwargs)


_client = (razorpay.Client(session=_TimeoutSession(), auth=(KEY_ID, KEY_SECRET))
           if _has_key_pair and razorpay else None)


def _configured_key_mode() -> str:
    if KEY_ID.startswith("rzp_test_"):
        return "test"
    if KEY_ID.startswith("rzp_live_"):
        return "live"
    return "invalid"


def _gateway_mode() -> str:
    if not PAYMENTS_ENABLED:
        return "disabled"
    key_mode = _configured_key_mode()
    if _client and WEBHOOK_SECRET and key_mode in {"test", "live"}:
        return key_mode
    if PAYMENTS_MOCK and not _has_any_gateway_secret:
        return "mock"
    return "misconfigured"


REAL_GATEWAY_MODES = {"test", "live"}
PAYMENT_FETCH_RETRY_DELAYS = (0.0, 0.4, 1.0)


class OrderInput(BaseModel):
    amount_inr: float
    coupon_code: Optional[str] = None


def public_config() -> dict:
    mode = _gateway_mode()
    return {
        "enabled": mode in REAL_GATEWAY_MODES or mode == "mock",
        "gateway_mode": mode,
        "key_id": KEY_ID if mode in REAL_GATEWAY_MODES else None,
        "tiers": pricing.tiers(),
        "token_price_inr": pricing.SETTINGS.TOKEN_PRICE_INR,
    }


def _validated_amount(amount_inr: float) -> float:
    amount = float(amount_inr)
    if not math.isfinite(amount):
        raise HTTPException(status_code=400, detail="Recharge amount must be a finite number")
    amount = round(amount, 2)
    if amount < 1:
        raise HTTPException(status_code=400, detail="Minimum recharge is INR 1")
    if amount > 100000:
        raise HTTPException(status_code=400, detail="Maximum recharge is INR 100,000")
    return amount


def _validate_gateway_entity(payment: dict, entity: dict, *, captured: bool) -> None:
    if not isinstance(entity.get("id"), str) or not entity["id"]:
        raise ValueError("gateway payment ID missing")
    expected_amount = int(payment.get("amount_paise") or round(float(payment["amount_inr"]) * 100))
    if entity.get("order_id") != payment.get("gateway_order_id"):
        raise ValueError("gateway order mismatch")
    if int(entity.get("amount", -1)) != expected_amount:
        raise ValueError("gateway amount mismatch")
    if str(entity.get("currency", "")).upper() != "INR":
        raise ValueError("gateway currency mismatch")
    if captured and entity.get("status") != "captured":
        raise ValueError("gateway payment is not captured")


async def _fetch_gateway_payment(payment_id: str) -> Optional[dict]:
    """Retry the read-only fetch for brief network or gateway interruptions."""
    for attempt, delay in enumerate(PAYMENT_FETCH_RETRY_DELAYS, 1):
        if delay:
            await asyncio.sleep(delay)
        try:
            return await asyncio.to_thread(_client.payment.fetch, payment_id)
        except Exception as exc:
            logger.warning(
                "Razorpay payment fetch attempt %s/%s failed: %s",
                attempt,
                len(PAYMENT_FETCH_RETRY_DELAYS),
                type(exc).__name__,
            )
    return None


@router.get("/config")
async def config(user: dict = Depends(get_current_user)):
    return public_config()


@router.post("/order")
async def create_order(body: OrderInput, request: Request,
                       user: dict = Depends(get_current_user)):
    mode = _gateway_mode()
    if mode == "disabled":
        raise HTTPException(status_code=503, detail="Payments are temporarily unavailable")
    if mode == "misconfigured":
        logger.error("Payment creation rejected because gateway configuration is incomplete")
        raise HTTPException(status_code=503, detail="Payment gateway is not configured")

    amount_inr = _validated_amount(body.amount_inr)
    q = pricing.quote(amount_inr)
    cpn = await coupons.validate(body.coupon_code, user, amount_inr, q["base_tokens"]) \
        if body.coupon_code else {"ok": False, "bonus_tokens": 0}
    coupon_bonus = cpn.get("bonus_tokens", 0) if cpn.get("ok") else 0
    total_tokens = q["total_tokens"] + coupon_bonus

    payment_id = new_id()
    amount_paise = int(round(amount_inr * 100))
    if mode in REAL_GATEWAY_MODES:
        try:
            order = await asyncio.to_thread(
                _client.order.create,
                {"amount": amount_paise, "currency": "INR",
                 "payment_capture": 1, "receipt": payment_id[:40]},
            )
        except Exception:
            logger.exception("Razorpay order creation failed")
            raise HTTPException(
                status_code=503,
                detail="Payment gateway is temporarily unavailable; try again",
            )
        try:
            valid_order = (
                isinstance(order.get("id"), str)
                and bool(order["id"])
                and int(order.get("amount", -1)) == amount_paise
                and str(order.get("currency", "")).upper() == "INR"
            )
        except (AttributeError, TypeError, ValueError):
            valid_order = False
        if not valid_order:
            logger.error("Razorpay returned an invalid order response")
            raise HTTPException(status_code=502, detail="Payment gateway returned an invalid order")
        gateway_order_id = order["id"]
    else:
        gateway_order_id = f"order_mock_{payment_id[:12]}"

    doc = {
        "payment_id": payment_id,
        "user_id": user["user_id"],
        "gateway_order_id": gateway_order_id,
        "gateway_payment_id": None,
        "gateway_mode": mode,
        "amount_inr": amount_inr,
        "amount_paise": amount_paise,
        "currency": "INR",
        "status": "CREATED",
        "payment_method": None,
        "gateway_fee": 0,
        "tokens_credited": 0,
        "tokens_quoted": total_tokens,
        "base_tokens": q["base_tokens"],
        "bonus_tokens": q["bonus_tokens"],
        "coupon_bonus": coupon_bonus,
        "coupon_id": (cpn.get("coupon") or {}).get("code") if cpn.get("ok") else None,
        "created_at": now_iso(),
        "verified_at": None,
        "failure_reason": None,
        "refund_status": None,
    }
    await db.payments.insert_one(doc)
    await audit("PAYMENT_CREATED", user_id=user["user_id"], request=request,
                reference=payment_id, amount_inr=amount_inr, tokens=total_tokens,
                gateway_mode=mode)
    return {
        "payment_id": payment_id,
        "gateway_order_id": gateway_order_id,
        "amount_paise": amount_paise,
        "key_id": KEY_ID if mode in REAL_GATEWAY_MODES else None,
        "gateway_mode": mode,
        "quote": q,
        "coupon_bonus": coupon_bonus,
        "total_tokens": total_tokens,
    }


async def _credit_payment(payment: dict, gateway_payment_id: str,
                          method: str = None) -> bool:
    """Idempotently mark a payment captured and credit it once.

    The status guard prevents concurrent duplicate callbacks. A standalone
    MongoDB deployment cannot make the payment update and ledger mutation one
    transaction; reconciliation remains required for a process crash between
    those operations.
    """
    updated = await db.payments.find_one_and_update(
        {"payment_id": payment["payment_id"], "status": {"$ne": "CAPTURED"}},
        {"$set": {"status": "CAPTURED", "gateway_payment_id": gateway_payment_id,
                  "payment_method": method, "verified_at": now_iso()}},
    )
    if not updated:
        return False
    tokens = int(payment.get("tokens_quoted", 0))
    await credits.credit(payment["user_id"], tokens, credits.RECHARGE,
                         payment_id=payment["payment_id"], reference="Wallet recharge")
    await db.payments.update_one(
        {"payment_id": payment["payment_id"]},
        {"$set": {"tokens_credited": tokens}},
    )
    if payment.get("coupon_id"):
        coupon = await db.coupons.find_one({"code": payment["coupon_id"]})
        if coupon:
            await coupons.record_redemption(coupon, payment["user_id"], payment["payment_id"])
            await audit("COUPON_APPLIED", user_id=payment["user_id"],
                        reference=payment["coupon_id"])
    await audit("PAYMENT_CAPTURED", user_id=payment["user_id"],
                reference=payment["payment_id"], tokens=tokens)
    return True


@router.post("/verify")
async def verify(request: Request, user: dict = Depends(get_current_user)):
    """Verify Checkout success data and confirm capture with Razorpay."""
    try:
        body = await request.json()
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid payment response")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Invalid payment response")

    order_id = body.get("razorpay_order_id") or body.get("gateway_order_id")
    payment = await db.payments.find_one({"gateway_order_id": order_id})
    if not payment:
        raise HTTPException(status_code=404, detail="Order not found")
    if payment["user_id"] != user["user_id"]:
        raise HTTPException(status_code=403, detail="Not your order")

    mode = payment.get("gateway_mode") or _gateway_mode()
    if mode == "mock":
        if _gateway_mode() != "mock":
            raise HTTPException(status_code=503, detail="Mock payments are disabled")
        gateway_payment_id = f"pay_mock_{payment['payment_id'][:12]}"
        credited = await _credit_payment(payment, gateway_payment_id, method="mock")
    elif mode in REAL_GATEWAY_MODES:
        if _gateway_mode() not in REAL_GATEWAY_MODES:
            raise HTTPException(status_code=503, detail="Payment gateway is unavailable")
        required = ("razorpay_order_id", "razorpay_payment_id", "razorpay_signature")
        if any(not isinstance(body.get(field), str) or not body[field] for field in required):
            raise HTTPException(status_code=400, detail="Incomplete payment response")
        try:
            await asyncio.to_thread(
                _client.utility.verify_payment_signature,
                {field: body[field] for field in required},
            )
        except Exception:
            await audit("PAYMENT_SIGNATURE_REJECTED", user_id=user["user_id"],
                        reference=payment["payment_id"])
            raise HTTPException(status_code=400, detail="Payment signature verification failed")

        entity = await _fetch_gateway_payment(body["razorpay_payment_id"])
        if entity is None:
            # The signed webhook is the primary completion path. It may have
            # credited this order while the browser callback was in flight.
            refreshed = await db.payments.find_one({"payment_id": payment["payment_id"]})
            balance = await credits.get_balance(user["user_id"])
            if (refreshed and refreshed.get("status") == "CAPTURED"
                    and int(refreshed.get("tokens_credited", 0) or 0) > 0):
                return {
                    "status": "CAPTURED",
                    "tokens_credited": 0,
                    "balance": balance,
                    "idempotent": True,
                }
            return {
                "status": "PENDING",
                "tokens_credited": 0,
                "balance": balance,
                "idempotent": False,
            }
        try:
            _validate_gateway_entity(payment, entity, captured=False)
        except (TypeError, ValueError):
            logger.error("Razorpay callback payment details did not match the stored order")
            raise HTTPException(status_code=400, detail="Payment details do not match the order")

        gateway_status = entity.get("status")
        if gateway_status in {"authorized", "created"}:
            await db.payments.update_one(
                {"payment_id": payment["payment_id"], "status": {"$ne": "CAPTURED"}},
                {"$set": {"status": "AUTHORIZED", "gateway_payment_id": entity.get("id"),
                          "payment_method": entity.get("method")}},
            )
            return {"status": "PENDING", "tokens_credited": 0,
                    "balance": await credits.get_balance(user["user_id"]), "idempotent": False}
        if gateway_status != "captured":
            raise HTTPException(status_code=409,
                                detail="Payment has not reached captured status")
        credited = await _credit_payment(payment, entity["id"], method=entity.get("method"))
    else:
        raise HTTPException(status_code=503, detail="Payment gateway is unavailable")

    return {
        "status": "CAPTURED",
        "tokens_credited": payment.get("tokens_quoted") if credited else 0,
        "balance": await credits.get_balance(user["user_id"]),
        "idempotent": not credited,
    }


async def _claim_webhook_event(event_id: str, event_name: str) -> bool:
    now_epoch = int(time.time())
    try:
        await db.webhook_events.insert_one({
            "event_id": event_id,
            "event": event_name,
            "status": "PROCESSING",
            "attempts": 1,
            "started_at": now_iso(),
            "started_at_epoch": now_epoch,
            "processed_at": None,
        })
        return True
    except DuplicateKeyError:
        existing = await db.webhook_events.find_one({"event_id": event_id}) or {}
        if existing.get("status") == "PROCESSED":
            return False
        claimed = await db.webhook_events.find_one_and_update(
            {"event_id": event_id,
             "$or": [
                 {"status": "FAILED"},
                 {"status": "PROCESSING", "started_at_epoch": {"$lt": now_epoch - 300}},
             ]},
            {"$set": {"status": "PROCESSING", "event": event_name,
                      "started_at": now_iso(), "started_at_epoch": now_epoch},
             "$inc": {"attempts": 1}},
            return_document=ReturnDocument.AFTER,
        )
        if claimed:
            return True
        raise HTTPException(status_code=409, detail="Webhook event is already processing")


@router.post("/webhook")
async def webhook(request: Request):
    mode = _gateway_mode()
    if mode not in REAL_GATEWAY_MODES or not WEBHOOK_SECRET:
        logger.error("Razorpay webhook rejected because secure gateway configuration is incomplete")
        raise HTTPException(status_code=503, detail="Payment webhook is not configured")

    payload = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "")
    expected = hmac.new(WEBHOOK_SECRET.encode(), payload, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=400, detail="Invalid webhook signature")
    try:
        data = json.loads(payload.decode() or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid webhook payload")
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Invalid webhook payload")

    event_name = str(data.get("event", ""))
    event_id = str(request.headers.get("X-Razorpay-Event-Id") or data.get("id")
                   or f"sha256:{hashlib.sha256(payload).hexdigest()}")
    if not await _claim_webhook_event(event_id, event_name):
        return {"status": "duplicate_ignored"}

    try:
        entity = (((data.get("payload") or {}).get("payment") or {}).get("entity")) or {}
        order_id = entity.get("order_id")
        if event_name in {"payment.captured", "order.paid"}:
            if not order_id:
                raise HTTPException(status_code=400, detail="Captured payment has no order ID")
            payment = await db.payments.find_one({"gateway_order_id": order_id})
            if payment:
                try:
                    _validate_gateway_entity(payment, entity, captured=True)
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400,
                                        detail="Webhook payment does not match the order")
                await _credit_payment(payment, entity.get("id"), method=entity.get("method"))
        elif event_name == "payment.failed" and order_id:
            payment = await db.payments.find_one({"gateway_order_id": order_id})
            if payment:
                try:
                    _validate_gateway_entity(payment, entity, captured=False)
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400,
                                        detail="Failed payment does not match the order")
                await db.payments.update_one(
                    {"payment_id": payment["payment_id"], "status": {"$ne": "CAPTURED"}},
                    {"$set": {"status": "FAILED",
                              "gateway_payment_id": entity.get("id"),
                              "failure_reason": entity.get("error_description")}},
                )

        await db.webhook_events.update_one(
            {"event_id": event_id},
            {"$set": {"status": "PROCESSED", "processed_at": now_iso(), "last_error": None}},
        )
        return {"status": "processed"}
    except HTTPException as exc:
        await db.webhook_events.update_one(
            {"event_id": event_id},
            {"$set": {"status": "FAILED", "last_error": str(exc.detail)[:200]}},
        )
        raise
    except Exception as exc:
        await db.webhook_events.update_one(
            {"event_id": event_id},
            {"$set": {"status": "FAILED", "last_error": type(exc).__name__}},
        )
        logger.exception("Razorpay webhook processing failed")
        raise HTTPException(status_code=500, detail="Webhook processing failed")


@router.get("/history")
async def history(user: dict = Depends(get_current_user)):
    rows = await db.payments.find({"user_id": user["user_id"]}).sort("created_at", -1).to_list(100)
    for row in rows:
        row.pop("_id", None)
    return rows
