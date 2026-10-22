"""Daily fal.ai budget for autopilot clips (owner 2026-10-22: "use fal cloud model till daily limits exhausted …
once exhausted will fall back to local gpu").

One document per IST day in db.settings: {"key": "cloud_clip_budget:<date>", "spent_usd", "clips", "exhausted"}.
A scene goes to the cloud only while the day's spend is under AUTOPILOT_CLOUD_DAILY_USD and fal has not refused for
lack of credit; afterwards every autopilot clip that day renders on the local GPU (studio Wan2.2), with one Telegram
note when the switch happens.
"""
import datetime
import os
import re
from datetime import timedelta, timezone

from db import db

IST = timezone(timedelta(hours=5, minutes=30))
# fal answers 401/402/403 or a "balance"/"credit" message when the account cannot pay
CREDIT_ERROR = re.compile(r"submit failed (401|402|403)|insufficient|balance|credit|exhausted|locked|quota|billing", re.I)


def cap_usd() -> float:
    return float(os.environ.get("AUTOPILOT_CLOUD_DAILY_USD", "15"))


def _key() -> str:
    return "cloud_clip_budget:" + datetime.datetime.now(IST).strftime("%Y-%m-%d")


async def today() -> dict:
    return await db.settings.find_one({"key": _key()}) or {"spent_usd": 0.0, "clips": 0, "exhausted": ""}


async def available(estimate_usd: float = 0.0) -> bool:
    d = await today()
    return not d.get("exhausted") and float(d.get("spent_usd") or 0) + estimate_usd <= cap_usd()


async def spend(usd: float):
    await db.settings.update_one({"key": _key()}, {"$inc": {"spent_usd": float(usd), "clips": 1}}, upsert=True)


async def exhaust(reason: str):
    before = await db.settings.find_one_and_update({"key": _key()}, {"$set": {"exhausted": reason[:200]}}, upsert=True)
    if not (before or {}).get("exhausted"):  # first refusal of the day: tell the owner once
        try:
            import health
            health.telegram(f"☁️→🖥 fal cloud clips stopped for today ({reason[:120]}); autopilot clips now render on the local GPU.")
        except Exception:
            pass
