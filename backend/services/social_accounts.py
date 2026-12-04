"""Per-account YouTube channel + Instagram account + Facebook Page links.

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
    yt, ig, app = doc.get("youtube") or {}, doc.get("instagram") or {}, doc.get("youtube_app") or {}
    fb = doc.get("facebook") or {}
    return {"yt_refresh": yt.get("refresh_token", ""),
            "fb_page": fb.get("page_id", ""), "fb_token": fb.get("page_token", ""),
            "ig_token": ig.get("access_token", ""), "ig_user": ig.get("user_id", ""),
            "yt_client_id": app.get("client_id", ""), "yt_client_secret": app.get("client_secret", "")}


def app_of(doc: dict) -> dict:
    """The account's own Google OAuth client (or {} → the app-wide one), in services.social.yt_app form."""
    app = (doc or {}).get("youtube_app") or {}
    return {"yt_client_id": app.get("client_id", ""), "yt_client_secret": app.get("client_secret", "")}


async def drive_config(user_id: str) -> dict:
    doc = await load(user_id)
    drive = doc.get("drive") or {}
    return {"refresh_token": drive.get("refresh_token", ""), "app": app_of(doc)}


async def save_drive(user_id: str, refresh_token: str):
    await db.social_accounts.update_one({"_id": user_id}, {"$set": {
        "drive": {"refresh_token": refresh_token, "connected_at": _now()}, "updated_at": _now()}}, upsert=True)


async def set_youtube_app(user_id: str, client_id: str, client_secret: str = None):
    """Store an account's own Google OAuth client. Changing the client invalidates the old channel link (a refresh
    token only works with the client that issued it), so the link is cleared and must be made again."""
    doc = await load(user_id)
    old = (doc.get("youtube_app") or {})
    app = {"client_id": client_id.strip(), "client_secret": (client_secret if client_secret is not None
                                                            else old.get("client_secret", "")).strip(),
           "updated_at": _now()}
    upd = {"$set": {"youtube_app": app, "updated_at": _now()}}
    if old.get("client_id") != app["client_id"]:
        upd["$unset"] = {"youtube": ""}
    await db.social_accounts.update_one({"_id": user_id}, upd, upsert=True)


async def bind_owner(user_id: str):
    """Bind one account's social credentials to the current context. Returns a reset token."""
    return social.bind(creds_from(await load(user_id)))


def public(doc: dict) -> dict:
    """Connection status without any secret values."""
    yt, ig = doc.get("youtube") or {}, doc.get("instagram") or {}
    app = doc.get("youtube_app") or {}
    drive = doc.get("drive") or {}
    fb = doc.get("facebook") or {}
    return {
        "youtube_app": {"own_client": bool(app.get("client_id")), "client_id": app.get("client_id", ""),
                        "has_secret": bool(app.get("client_secret"))},
        "youtube": {"connected": bool(yt.get("refresh_token")), "channel_id": yt.get("channel_id", ""),
                    "title": yt.get("title", ""), "connected_at": yt.get("connected_at")},
        "drive": {"connected": bool(drive.get("refresh_token")), "connected_at": drive.get("connected_at")},
        "facebook": {"connected": bool(fb.get("page_token") and fb.get("page_id")),
                     "page_id": fb.get("page_id", ""), "page_name": fb.get("page_name", ""),
                     "connected_at": fb.get("connected_at")},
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


async def save_facebook(user_id: str, page_id: str, page_token: str, page_name: str):
    await db.social_accounts.update_one({"_id": user_id}, {"$set": {"facebook": {
        "page_id": page_id, "page_token": page_token, "page_name": page_name,
        "connected_at": _now()}, "updated_at": _now()}}, upsert=True)


async def clear(user_id: str, platform: str):
    await db.social_accounts.update_one({"_id": user_id},
                                        {"$unset": {platform: ""}, "$set": {"updated_at": _now()}})


async def connected_owners() -> list:
    """user_ids with at least one platform linked."""
    out = []
    async for d in db.social_accounts.find({}, {"youtube.refresh_token": 1, "instagram.access_token": 1,
                                                "facebook.page_token": 1}):
        if (d.get("youtube") or {}).get("refresh_token") or (d.get("instagram") or {}).get("access_token") \
                or (d.get("facebook") or {}).get("page_token"):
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
