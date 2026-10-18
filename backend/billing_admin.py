"""Admin-only wallet dashboards (ported from NyAI's reports_admin.py):
business totals, daily operations report, balances, payments, ledger, CSV exports.
All aggregation is read-only over the billing collections.
"""
import csv
import io
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from billing_common import require_admin
from db import db
import payments

router = APIRouter(prefix="/api/admin/wallet")


def _csv_response(rows: list, fieldnames: list, filename: str) -> StreamingResponse:
    """Build a downloadable CSV StreamingResponse from a list of dicts."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow({k: r.get(k, "") for k in fieldnames})
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _day_bounds(day: str = None):
    if day:
        start = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    else:
        now = datetime.now(timezone.utc)
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    return start.isoformat(), end.isoformat()


def _iso(v):
    return v.isoformat() if isinstance(v, datetime) else (v or "")


async def _sum(collection, match, field):
    pipe = [{"$match": match}, {"$group": {"_id": None, "v": {"$sum": f"${field}"}}}]
    r = await collection.aggregate(pipe).to_list(1)
    return (r[0]["v"] if r else 0) or 0


async def _user_index() -> dict:
    out = {}
    async for u in db.users.find({}, {"_id": 0, "user_id": 1, "email": 1, "name": 1}):
        out[u.get("user_id")] = u
    return out


@router.get("/business")
async def business(day: str = Query(None), admin: dict = Depends(require_admin)):
    ds, de = _day_bounds(day)
    mstart = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()
    captured = {"status": "CAPTURED"}
    today_rev = await _sum(db.payments, {**captured, "verified_at": {"$gte": ds, "$lt": de}}, "amount_inr")
    month_rev = await _sum(db.payments, {**captured, "verified_at": {"$gte": mstart}}, "amount_inr")
    total_rev = await _sum(db.payments, captured, "amount_inr")
    # users.created_at is a BSON datetime in StoryForge, not an ISO string.
    d0, d1 = datetime.fromisoformat(ds), datetime.fromisoformat(de)
    return {
        "revenue": {"today": round(today_rev, 2), "month": round(month_rev, 2), "total": round(total_rev, 2)},
        "payments": {
            "successful": await db.payments.count_documents(captured),
            "failed": await db.payments.count_documents({"status": "FAILED"}),
            "created": await db.payments.count_documents({"status": "CREATED"}),
        },
        "users": {
            "total": await db.users.count_documents({}),
            "new_today": await db.users.count_documents({"created_at": {"$gte": d0, "$lt": d1}}),
            "paying": len(await db.payments.distinct("user_id", captured)),
        },
        "videos": {
            "total": await db.video_reservations.count_documents({}),
            "successful": await db.video_reservations.count_documents({"status": "CONSUMED"}),
            "failed": await db.video_reservations.count_documents({"status": "RELEASED"}),
            "in_progress": await db.video_reservations.count_documents({"status": "RESERVED"}),
            "today": await db.video_reservations.count_documents({"created_at": {"$gte": ds, "$lt": de}}),
            "own_key": await db.video_reservations.count_documents({"key_source": "user"}),
            "platform_key": await db.video_reservations.count_documents({"key_source": "platform"}),
        },
        "tokens": {
            "sold": await _sum(db.credit_ledger, {"type": {"$in": ["RECHARGE", "COUPON"]}}, "amount"),
            "signup_granted": await _sum(db.credit_ledger, {"type": "SIGNUP_BONUS"}, "amount"),
            "consumed": await _sum(db.video_reservations, {"status": "CONSUMED"}, "amount"),
            "refunded": await _sum(db.credit_ledger, {"type": "VIDEO_REFUND"}, "amount"),
            "outstanding": await _sum(db.users, {}, "balance"),
        },
        "gateway_mode": payments.public_config()["gateway_mode"],
    }


@router.get("/daily-report")
async def daily_report(day: str = Query(None), admin: dict = Depends(require_admin)):
    ds, de = _day_bounds(day)
    win = {"$gte": ds, "$lt": de}
    captured = {"status": "CAPTURED", "verified_at": win}
    gross = await _sum(db.payments, captured, "amount_inr")
    d0, d1 = datetime.fromisoformat(ds), datetime.fromisoformat(de)
    return {
        "date": ds,
        "users": {
            "new": await db.users.count_documents({"created_at": {"$gte": d0, "$lt": d1}}),
        },
        "revenue": {
            "payments_successful": await db.payments.count_documents(captured),
            "payments_failed": await db.payments.count_documents({"status": "FAILED", "created_at": win}),
            "collection": round(gross, 2),
        },
        "tokens": {
            "signup": await _sum(db.credit_ledger, {"type": "SIGNUP_BONUS", "created_at": win}, "amount"),
            "purchased": await _sum(db.credit_ledger, {"type": "RECHARGE", "created_at": win}, "amount"),
            "coupon": await _sum(db.credit_ledger, {"type": "COUPON", "created_at": win}, "amount"),
            "consumed": await _sum(db.video_reservations, {"status": "CONSUMED", "settled_at": win}, "amount"),
            "refunded": await _sum(db.credit_ledger, {"type": "VIDEO_REFUND", "created_at": win}, "amount"),
        },
        "videos": {
            "started": await db.video_reservations.count_documents({"created_at": win}),
            "completed": await db.video_reservations.count_documents({"status": "CONSUMED", "settled_at": win}),
            "failed": await db.video_reservations.count_documents({"status": "RELEASED", "settled_at": win}),
        },
    }


async def _user_rows(limit: int) -> list:
    spent = {r["_id"]: r for r in await db.video_reservations.aggregate([
        {"$group": {"_id": "$user_id", "videos": {"$sum": {"$cond": [{"$eq": ["$status", "CONSUMED"]}, 1, 0]}},
                    "tokens_used": {"$sum": {"$cond": [{"$eq": ["$status", "CONSUMED"]}, "$amount", 0]}}}}]).to_list(10000)}
    paid = {r["_id"]: r for r in await db.payments.aggregate([
        {"$match": {"status": "CAPTURED"}},
        {"$group": {"_id": "$user_id", "recharges": {"$sum": 1}, "paid_inr": {"$sum": "$amount_inr"}}}]).to_list(10000)}
    out = []
    async for u in db.users.find({}, {"_id": 0}).sort("created_at", -1).limit(limit):
        uid = u.get("user_id")
        s, p = spent.get(uid, {}), paid.get(uid, {})
        out.append({"user_id": uid, "name": u.get("name"), "email": u.get("email"),
                    "role": u.get("role", "user"), "balance": int(u.get("balance", 0) or 0),
                    "videos": s.get("videos", 0), "tokens_used": s.get("tokens_used", 0),
                    "recharges": p.get("recharges", 0), "paid_inr": round(p.get("paid_inr", 0), 2),
                    "created_at": _iso(u.get("created_at"))})
    return out


@router.get("/users")
async def users(admin: dict = Depends(require_admin)):
    return await _user_rows(500)


@router.get("/payments")
async def list_payments(status: str = Query(None), admin: dict = Depends(require_admin)):
    match = {"status": status.upper()} if status else {}
    idx = await _user_index()
    rows = await db.payments.find(match).sort("created_at", -1).to_list(200)
    for r in rows:
        r.pop("_id", None)
        r["email"] = (idx.get(r.get("user_id")) or {}).get("email", "")
    return rows


@router.get("/ledger")
async def ledger(admin: dict = Depends(require_admin)):
    idx = await _user_index()
    rows = await db.credit_ledger.find().sort("created_at", -1).to_list(200)
    for r in rows:
        r.pop("_id", None)
        r["email"] = (idx.get(r.get("user_id")) or {}).get("email", "")
    return rows


# ---------------- CSV exports ----------------
@router.get("/export/users.csv")
async def export_users(admin: dict = Depends(require_admin)):
    fields = ["user_id", "name", "email", "role", "balance", "videos", "tokens_used",
              "recharges", "paid_inr", "created_at"]
    return _csv_response(await _user_rows(5000), fields, "users.csv")


@router.get("/export/payments.csv")
async def export_payments(day: str = Query(None), status: str = Query(None),
                          admin: dict = Depends(require_admin)):
    match = {}
    if day:
        ds, de = _day_bounds(day)
        match["created_at"] = {"$gte": ds, "$lt": de}
    if status:
        match["status"] = status.upper()
    idx = await _user_index()
    rows = await db.payments.find(match).sort("created_at", -1).to_list(5000)
    data = [{"payment_id": r.get("payment_id", ""), "created_at": r.get("created_at", ""),
             "user_id": r.get("user_id", ""), "email": (idx.get(r.get("user_id")) or {}).get("email", ""),
             "amount_inr": r.get("amount_inr", ""), "tokens": r.get("tokens_credited") or r.get("tokens_quoted", ""),
             "status": r.get("status", ""), "coupon_code": r.get("coupon_id") or "",
             "gateway_mode": r.get("gateway_mode", ""),
             "gateway_order_id": r.get("gateway_order_id", ""),
             "gateway_payment_id": r.get("gateway_payment_id") or "",
             "verified_at": r.get("verified_at") or ""} for r in rows]
    return _csv_response(data, ["payment_id", "created_at", "user_id", "email", "amount_inr", "tokens",
                                "status", "coupon_code", "gateway_mode", "gateway_order_id",
                                "gateway_payment_id", "verified_at"],
                         f"payments_{day or 'all'}.csv")


@router.get("/export/ledger.csv")
async def export_ledger(day: str = Query(None), admin: dict = Depends(require_admin)):
    match = {}
    if day:
        ds, de = _day_bounds(day)
        match["created_at"] = {"$gte": ds, "$lt": de}
    idx = await _user_index()
    rows = await db.credit_ledger.find(match).sort("created_at", -1).to_list(10000)
    for r in rows:
        r["email"] = (idx.get(r.get("user_id")) or {}).get("email", "")
    return _csv_response(rows, ["created_at", "user_id", "email", "type", "amount", "balance_after",
                                "reference", "story_id", "payment_id", "coupon_id"],
                         f"ledger_{day or 'all'}.csv")


@router.get("/export/daily-report.csv")
async def export_daily_report(day: str = Query(None), admin: dict = Depends(require_admin)):
    rep = await daily_report(day=day, admin=admin)
    # Flatten the nested daily report into metric/value rows.
    flat = []
    for section, vals in rep.items():
        if isinstance(vals, dict):
            for k, v in vals.items():
                flat.append({"section": section, "metric": k, "value": v})
        else:
            flat.append({"section": "meta", "metric": section, "value": vals})
    return _csv_response(flat, ["section", "metric", "value"],
                         f"daily_report_{rep.get('date', day or 'today')[:10]}.csv")
