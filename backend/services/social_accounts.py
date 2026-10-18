"""Per-account YouTube channel + Instagram account links.

Each StoryForge account links its OWN channel/account; credentials live in
db.social_accounts {_id: user_id, youtube: {...}, instagram: {...}} and are
bound into services.social for the duration of a request or job, the same way
services.keys isolates provider API keys. Secrets never leave the backend.
"""
import secrets
from datetime import datetime, timedelta, timezone

from db import db
from services import social

OAUTH_STATE_TTL = timedelta(minutes=15)


def _now():
    return datetime.now(timezone.utc)


async def load(user_id: str) -> dict:
    if not user_id:
        return {}
    return await db.social_accounts.find_one({"_id": user_id}) or {}


def creds_from(doc: dict) -> dict:
    yt, ig = doc.get("youtube") or {}, doc.get("instagram") or {}
    return {"yt_refresh": yt.get("refresh_token", ""),
            "ig_token": ig.get("access_token", ""), "ig_user": ig.get("user_id", "")}


async def bind_owner(user_id: str):
    """Bind one account's social credentials to the current context. Returns a reset token."""
    return social.bind(creds_from(await load(user_id)))


def public(doc: dict) -> dict:
    """Connection status without any secret values."""
    yt, ig = doc.get("youtube") or {}, doc.get("instagram") or {}
    return {
        "youtube": {"connected": bool(yt.get("refresh_token")), "channel_id": yt.get("channel_id", ""),
                    "title": yt.get("title", ""), "connected_at": yt.get("connected_at")},
        "instagram": {"connected": bool(ig.get("access_token") and ig.get("user_id")),
                      "user_id": ig.get("user_id", ""), "username": ig.get("username", ""),
                      "token_hint": (ig.get("access_token", "")[:6] + "…") if ig.get("access_token") else "",
                      "connected_at": ig.get("connected_at")},
    }


async def save_youtube(user_id: str, refresh_token: str, channel: dict):
    await db.social_accounts.update_one({"_id": user_id}, {"$set": {"youtube": {
        "refresh_token": refresh_token, "channel_id": channel.get("channel_id", ""),
        "title": channel.get("title", ""), "connected_at": _now()}, "updated_at": _now()}}, upsert=True)


async def save_instagram(user_id: str, token: str, ig_user_id: str, username: str):
    await db.social_accounts.update_one({"_id": user_id}, {"$set": {"instagram": {
        "access_token": token, "user_id": ig_user_id, "username": username,
        "connected_at": _now()}, "updated_at": _now()}}, upsert=True)


async def clear(user_id: str, platform: str):
    await db.social_accounts.update_one({"_id": user_id},
                                        {"$unset": {platform: ""}, "$set": {"updated_at": _now()}})


async def connected_owners() -> list:
    """user_ids with at least one platform linked."""
    out = []
    async for d in db.social_accounts.find({}, {"youtube.refresh_token": 1, "instagram.access_token": 1}):
        if (d.get("youtube") or {}).get("refresh_token") or (d.get("instagram") or {}).get("access_token"):
            out.append(d["_id"])
    return out


# ---------- YouTube OAuth state (ties the Google callback to the account that started it) ----------
async def new_oauth_state(user_id: str) -> str:
    state = secrets.token_urlsafe(24)
    await db.oauth_states.insert_one({"_id": state, "user_id": user_id, "expires_at": _now() + OAUTH_STATE_TTL})
    return state


async def pop_oauth_state(state: str) -> str:
    if not state:
        return ""
    doc = await db.oauth_states.find_one_and_delete({"_id": state})
    if not doc:
        return ""
    exp = doc["expires_at"]
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    return doc["user_id"] if exp > _now() else ""
