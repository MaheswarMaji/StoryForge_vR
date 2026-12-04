"""Gemini Flash JSON calls for background work that must not wait on the shared script path (2026-11-21: history
research hit gemini.chat_json's quota circuit — opened by the script writer's 429s — and its short output cap cut a
facts list mid-string; the local fallback timed out on the busy CPU).

Same quota book as the scripts and the repair: every request counts in db.settings "gemini_requests"
(<key id>:<model>, per Google's Pacific quota day), so the scripts' own cap (director.PER_MODEL_DAY) sees it. Each
purpose has its own daily cap (GEMINI_<PURPOSE>_DAILY, default 40) so research can never starve the scripts.
JSON mode, long answers (maxOutputTokens 16384), key/model rotation; a refused request (429/5xx) is given back."""
import os

import httpx

from db import db
from services import gemini
from services.gemini_repair import LEDGER, REVIEW_MODELS, _daily_429, _field, _keys, _kid, _per_model_day

MODELS = REVIEW_MODELS


def _cap(purpose: str) -> int:
    return int(os.environ.get(f"GEMINI_{purpose.upper().replace('-', '_')}_DAILY", "40"))


async def _reserve(purpose: str, kid: str, model: str) -> bool:
    day = gemini._quota_day()
    shared, own, total = (f"days.{day}.{_field(kid, model)}", f"days.{day}.{purpose}:{_field(kid, model)}",
                          f"days.{day}.{purpose}_total")
    await db.settings.update_one(LEDGER, {"$setOnInsert": LEDGER}, upsert=True)
    limits = {shared: {"$not": {"$gte": _per_model_day()}}, total: {"$not": {"$gte": _cap(purpose)}}}
    # Keep the existing daily audit allowance. On models used by the script writer,
    # video audits may consume at most half of a key's daily slots.
    if purpose == "audit" and model in gemini.TEXT_MODELS:
        limits[own] = {"$not": {"$gte": _per_model_day() // 2}}
    if purpose == "visual_qc":
        # Leave per-key capacity for both scripts and full-cut audits.
        limits[own] = {"$not": {"$gte": max(1, _per_model_day() // 5)}}
        limits[shared] = {"$not": {"$gte": max(1, _per_model_day() // 2)}}
    res = await db.settings.update_one({**LEDGER, **limits}, {"$inc": {shared: 1, own: 1, total: 1}})
    return bool(res.modified_count)


async def _give_back(purpose: str, kid: str, model: str, daily: bool):
    day = gemini._quota_day()
    upd = {"$inc": {f"days.{day}.{purpose}:{_field(kid, model)}": -1, f"days.{day}.{purpose}_total": -1}}
    if daily:
        upd["$max"] = {f"days.{day}.{_field(kid, model)}": _per_model_day()}
    else:
        upd["$inc"][f"days.{day}.{_field(kid, model)}"] = -1
    await db.settings.update_one(LEDGER, upd)


async def json_call(purpose: str, system: str, prompt: str, temperature: float = 0.2, rounds: int = 3) -> dict:
    """One JSON answer; when every key/model was overloaded (503 / per-minute 429), waits a minute and tries again,
    up to `rounds` times (2026-11-21 evening: Google answered 503 on every model for minutes)."""
    import asyncio
    last = ""
    for r in range(rounds):
        try:
            return await _json_call_once(purpose, system, prompt, temperature)
        except RuntimeError as e:
            last = str(e)
            if r == rounds - 1 or not any(x in last for x in (" 503", " 500", " 429", "timeout", "unreadable")):
                raise
            print(f"[gemini-text] {purpose}: all models busy ({last[:80]}) — retry {r + 2}/{rounds} in 60 s", flush=True)
            await asyncio.sleep(60)
    raise RuntimeError(last)


async def _json_call_once(purpose: str, system: str, prompt: str, temperature: float = 0.2, images=()) -> dict:
    """One pass over every model and key. Raises RuntimeError when no key/model has quota or every attempt failed."""
    from services.llm import parse_json
    last = f"no Gemini key/model with {purpose} quota left today"
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [*images, {"text": prompt}]}],
            "generationConfig": {"temperature": temperature, "responseMimeType": "application/json",
                                 "maxOutputTokens": 16384}}
    async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=30)) as client:
        for model in MODELS:
            for key in _keys():
                kid = _kid(key)
                if not await _reserve(purpose, kid, model):
                    continue
                try:
                    r = await client.post(f"{gemini.BASE}/models/{model}:generateContent",
                                          headers={"x-goog-api-key": key}, json=body)
                except httpx.TimeoutException:
                    last = f"{model}: timeout (request counted)"
                    continue
                if r.status_code == 200:
                    cand = (r.json().get("candidates") or [{}])[0]
                    txt = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or []
                                  if not p.get("thought"))
                    try:
                        return parse_json(txt)
                    except Exception as e:  # cut off (finishReason MAX_TOKENS) or malformed: the next model
                        last = f"{model}: unreadable answer ({cand.get('finishReason', '?')}: {str(e)[:80]})"
                        continue
                last = f"{model}: {r.status_code} {r.text[:160]}".replace(key, "<key>")
                if r.status_code in (401, 403):
                    await _give_back(purpose, kid, model, daily=False)
                    gemini.mark_key_spent(key, forever=True)
                elif r.status_code == 429 or r.status_code >= 500:
                    await _give_back(purpose, kid, model, daily=_daily_429(r))
    raise RuntimeError(last)
