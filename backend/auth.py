"""Google Sign-In: the browser gets a Google ID token, we verify it directly with Google."""
import asyncio
import hashlib
import hmac
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
import os

from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from db import db

SESSION_COOKIE = "session_token"
SESSION_DAYS = 7

auth_router = APIRouter(prefix="/api/auth")

# The Razorpay webhook is authenticated by its HMAC signature, not a session.
EXEMPT_PREFIXES = ("/api/auth", "/api/oauth/callback", "/api/media-health", "/api/payments/webhook")


def _email_set(var):
    return {e.strip().lower() for e in os.environ.get(var, "").split(",") if e.strip()}


def admin_emails():
    """Only these Google accounts are admins (comma-separated ADMIN_EMAILS)."""
    return _email_set("ADMIN_EMAILS")


def is_admin_email(email):
    return (email or "").strip().lower() in admin_emails()


def auth_required():
    """AUTH_REQUIRED=true makes every /api route need a signed-in Google session."""
    return os.environ.get("AUTH_REQUIRED", "").strip().lower() in ("1", "true", "yes")


# ---------- access allowlist ----------
# Strict: only admins, ALLOWED_EMAILS (.env) and the admin-managed list in
# db.settings {"key": "access_allowlist"} may use the app. An empty list means
# admins only. Checked on every request, so removing an email revokes access.
ALLOWLIST_KEY = "access_allowlist"
_ALLOW_CACHE = {"emails": set(), "ts": 0.0}
_ALLOW_TTL = 15.0


def normalize_email(email):
    return (email or "").strip().lower()


async def allowlist_emails() -> set:
    if time.monotonic() - _ALLOW_CACHE["ts"] > _ALLOW_TTL:
        doc = await db.settings.find_one({"key": ALLOWLIST_KEY}) or {}
        _ALLOW_CACHE["emails"] = {normalize_email(e) for e in doc.get("emails", []) if e}
        _ALLOW_CACHE["ts"] = time.monotonic()
    return _ALLOW_CACHE["emails"]


def invalidate_allowlist():
    _ALLOW_CACHE["ts"] = 0.0


async def email_allowed(email):
    """Admins are always allowed; everyone else must be on the allowlist."""
    email = normalize_email(email)
    if not email:
        return False
    return (email in admin_emails() or email in _email_set("ALLOWED_EMAILS")
            or email in await allowlist_emails())


# ---------- signed media links (Instagram must fetch videos without a session) ----------
def _media_secret() -> bytes:
    return (os.environ.get("MEDIA_URL_SECRET") or os.environ.get("RAZORPAY_WEBHOOK_SECRET")
            or google_client_id() or "storyforge").encode()


def _media_sig(path: str, exp: int) -> str:
    return hmac.new(_media_secret(), f"{path}|{exp}".encode(), hashlib.sha256).hexdigest()[:32]


def sign_media_path(path: str, ttl_seconds: int = 86400) -> str:
    """Return ``path`` (e.g. /api/media/final/x.mp4) with an expiring signature."""
    exp = int(time.time()) + ttl_seconds
    return f"{path}?exp={exp}&sig={_media_sig(path, exp)}"


def media_signature_ok(path: str, exp: str, sig: str) -> bool:
    try:
        exp_i = int(exp)
    except (TypeError, ValueError):
        return False
    return exp_i >= time.time() and hmac.compare_digest(_media_sig(path, exp_i), sig or "")


async def session_access(request: Request):
    """(user_id, None) for a valid session of an allowed email, else (None, (status, detail)).
    A session whose email has been removed from the allowlist is deleted."""
    token = _token_from(request)
    if not token:
        return None, (401, "login required")
    doc = await db.user_sessions.find_one({"session_token": token}, {"_id": 0})
    if not doc or _utc(doc.get("expires_at")) < datetime.now(timezone.utc):
        return None, (401, "session expired — sign in again")
    if not await email_allowed(doc.get("email")):
        await db.user_sessions.delete_one({"session_token": token})
        return None, (401, "access revoked — this account is not on the StoryForge access list")
    return doc.get("user_id"), None


def google_client_id():
    return os.environ.get("GOOGLE_CLIENT_ID", "").strip()


def _cookie_flags():
    """The app is same-origin (Caddy serves the UI and /api), so Lax is enough.
    Set COOKIE_SECURE=true when the site is served over https."""
    secure = os.environ.get("COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes")
    return {"secure": secure, "samesite": "lax"}


def _utc(v):
    if isinstance(v, str):
        v = datetime.fromisoformat(v)
    if isinstance(v, datetime) and v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v


def _token_from(request: Request) -> str:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        header = request.headers.get("authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    return token


async def verify_auth(request: Request):
    if not auth_required():
        return
    path = request.url.path
    if path in ("/api", "/api/") or any(path.startswith(p) for p in EXEMPT_PREFIXES):
        return
    uid, err = await session_access(request)
    if err:
        raise HTTPException(*err)
    request.state.user_id = uid


class SessionBody(BaseModel):
    credential: str  # Google ID token (JWT) from Google Identity Services


@auth_router.get("/config")
async def auth_config():
    return {"google_client_id": google_client_id(), "auth_required": auth_required()}


@auth_router.post("/session")
async def create_session(body: SessionBody, response: Response):
    client_id = google_client_id()
    if not client_id:
        raise HTTPException(503, "GOOGLE_CLIENT_ID is not set in backend/.env")
    try:
        data = await asyncio.to_thread(
            google_id_token.verify_oauth2_token, body.credential, google_requests.Request(), client_id,
            clock_skew_in_seconds=int(os.environ.get("GOOGLE_CLOCK_SKEW_SECONDS", "10")))
    except ValueError as e:
        print(f"[auth] google token rejected: {e}", flush=True)
        raise HTTPException(401, "Google sign-in could not be verified")
    email = (data.get("email") or "").lower()
    if not email or not data.get("email_verified"):
        raise HTTPException(401, "Google account email is not verified")
    if not await email_allowed(email):
        print(f"[auth] sign-in blocked (not on allowlist): {email}", flush=True)
        raise HTTPException(403, f"{email} is not on the StoryForge access list. Ask the admin to add you.")
    user = await db.users.find_one({"email": email}, {"_id": 0})
    if not user:
        user = {"user_id": f"user_{uuid.uuid4().hex[:12]}", "email": email,
                "name": data.get("name", ""), "picture": data.get("picture", ""),
                "role": "admin" if is_admin_email(email) else "user",
                "created_at": datetime.now(timezone.utc)}
        await db.users.insert_one(dict(user))
    else:
        await db.users.update_one(
            {"user_id": user["user_id"]},
            {"$set": {"name": data.get("name", user.get("name", "")),
                      "picture": data.get("picture", user.get("picture", ""))}})
    import credits
    await credits.grant_signup_bonus(user["user_id"])
    session_token = secrets.token_urlsafe(32)
    await db.user_sessions.insert_one({
        "user_id": user["user_id"], "email": email, "session_token": session_token,
        "expires_at": datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS),
        "created_at": datetime.now(timezone.utc)})
    response.set_cookie(SESSION_COOKIE, session_token, max_age=SESSION_DAYS * 86400,
                        path="/", httponly=True, **_cookie_flags())
    return {"user": {k: user[k] for k in ("user_id", "email", "name", "picture")}}


async def optional_user_id(request: "Request") -> str:
    """Best-effort user attribution when a session cookie/bearer is present; never raises."""
    try:
        token = _token_from(request)
        if not token:
            return ""
        sess = await db.user_sessions.find_one({"session_token": token}, {"_id": 0})
        return (sess or {}).get("user_id", "")
    except Exception:
        return ""


@auth_router.get("/me")
async def me(request: Request):
    token = _token_from(request)
    if not token:
        if auth_required():
            raise HTTPException(401, "login required")
        return Response(status_code=204)
    uid, err = await session_access(request)
    if err:
        raise HTTPException(*err)
    user = await db.users.find_one({"user_id": uid}, {"_id": 0})
    if not user:
        raise HTTPException(401, "user not found")
    out = {k: user.get(k) for k in ("user_id", "email", "name", "picture")}
    out["is_admin"] = is_admin_email(user.get("email"))
    import credits
    await credits.grant_signup_bonus(user["user_id"])
    out["balance"] = await credits.get_balance(user["user_id"])
    return out


@auth_router.post("/logout")
async def logout(request: Request, response: Response):
    token = _token_from(request)
    if token:
        await db.user_sessions.delete_one({"session_token": token})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}
