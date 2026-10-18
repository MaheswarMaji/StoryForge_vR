"""Usage-credit pricing and recharge bonus computation (ported from NyAI).

One usage credit costs ``TOKEN_PRICE_INR`` (INR 1 by default). The quoted
amount is the final amount charged; no tax is calculated or displayed.
"""
import math

from billing_common import SETTINGS


def bonus_fraction(amount_inr: float) -> float:
    for min_amt, frac in sorted(SETTINGS.BONUS_TIERS, reverse=True):
        if amount_inr >= min_amt:
            return frac
    return 0.0


def quote(amount_inr: float) -> dict:
    """Return the credit breakdown for a recharge of ``amount_inr``."""
    amount_inr = round(float(amount_inr), 2)
    base_tokens = int(math.floor(amount_inr / SETTINGS.TOKEN_PRICE_INR))
    frac = bonus_fraction(amount_inr)
    bonus_tokens = int(math.floor(base_tokens * frac))
    return {
        "amount_inr": amount_inr,
        "token_price_inr": SETTINGS.TOKEN_PRICE_INR,
        "base_tokens": base_tokens,
        "bonus_fraction": frac,
        "bonus_tokens": bonus_tokens,
        "total_tokens": base_tokens + bonus_tokens,
    }


def tiers() -> list:
    return [{"min_inr": m, "bonus_pct": round(f * 100)} for m, f in sorted(SETTINGS.BONUS_TIERS)]
