"""User-facing wallet: balance, ledger history, and pricing quote preview."""
from fastapi import APIRouter, Depends

from billing_common import SETTINGS, get_current_user
import credits
import pricing

router = APIRouter(prefix="/api/wallet")


@router.get("")
async def wallet(user: dict = Depends(get_current_user)):
    await credits.grant_signup_bonus(user["user_id"])
    bal = await credits.get_balance(user["user_id"])
    source = await credits.key_source(user["user_id"])
    return {"balance": bal,
            "key_source": source,
            "video_cost": credits.video_cost(source),
            "video_costs": credits.costs(),
            "signup_bonus": SETTINGS.SIGNUP_BONUS_TOKENS,
            "token_price_inr": SETTINGS.TOKEN_PRICE_INR,
            "tiers": pricing.tiers(),
            "price_list": pricing.price_list()}


@router.get("/ledger")
async def ledger(user: dict = Depends(get_current_user)):
    return await credits.list_ledger(user["user_id"])


@router.get("/quote")
async def quote(amount_inr: float, user: dict = Depends(get_current_user)):
    return pricing.quote(amount_inr)
