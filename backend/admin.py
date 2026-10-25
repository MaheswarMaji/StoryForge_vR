"""Admin console: monitor all accounts, channels, video performance, revenue estimate, queue health."""
import os
import re
from asyncio import to_thread as _to_thread
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from auth import _token_from, _utc, is_admin_email
from db import db

admin_router = APIRouter(prefix="/api/admin")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _fix(doc):
    if doc.get("_id") is not None and not isinstance(doc["_id"], str):
        doc["_id"] = str(doc["_id"])
    doc["id"] = doc.pop("_id")
    return doc


def _iso(v):
    return v.isoformat() if isinstance(v, datetime) else v


async def verify_admin(request: Request):
    token = _token_from(request)
    if not token:
        raise HTTPException(401, "login required")
    sess = await db.user_sessions.find_one({"session_token": token}, {"_id": 0})
    if not sess or _utc(sess.get("expires_at")) < datetime.now(timezone.utc):
        raise HTTPException(401, "session expired")
    user = await db.users.find_one({"user_id": sess["user_id"]}, {"_id": 0})
    if not user:
        raise HTTPException(401, "user not found")
    if not is_admin_email(user.get("email")):
        raise HTTPException(403, "admin access required")
    request.state.user_id = user["user_id"]
    return user


async def _yt_stats(video_ids):
    from services import social
    try:
        return await _to_thread(social.yt_video_stats, video_ids)
    except Exception as e:
        print(f"[admin] yt stats failed: {str(e)[:120]}", flush=True)
        return {}


async def _yt_channel():
    from services import social
    try:
        return await _to_thread(social.yt_channel_info)
    except Exception as e:
        print(f"[admin] yt channel info failed: {str(e)[:120]}", flush=True)
        return {}


async def _story_counts() -> dict:
    """Per-owner story / rendered-video / published counts in one aggregation."""
    has = lambda f: {"$cond": [{"$gt": [{"$strLenCP": {"$ifNull": [f, ""]}}, 0]}, 1, 0]}
    rows = await db.stories.aggregate([{"$group": {
        "_id": {"$ifNull": ["$owner_id", ""]},
        "stories": {"$sum": 1},
        "videos": {"$sum": has("$media.final")},
        "yt_published": {"$sum": has("$publish.youtube.video_id")},
        "ig_published": {"$sum": has("$publish.instagram.post_id")},
        "published": {"$sum": {"$cond": [{"$or": [
            {"$gt": [{"$strLenCP": {"$ifNull": ["$publish.youtube.video_id", ""]}}, 0]},
            {"$gt": [{"$strLenCP": {"$ifNull": ["$publish.instagram.post_id", ""]}}, 0]}]}, 1, 0]}},
    }}]).to_list(10000)
    return {r["_id"]: r for r in rows}


async def _gather_accounts():
    from services import social_accounts
    counts = await _story_counts()
    links = {d["_id"]: social_accounts.public(d) async for d in db.social_accounts.find({})}
    accounts = []
    empty = {"stories": 0, "videos": 0, "published": 0, "yt_published": 0, "ig_published": 0}
    async for u in db.users.find({}, {"_id": 0}).sort("created_at", 1):
        c = counts.get(u["user_id"], empty)
        link = links.get(u["user_id"]) or social_accounts.public({})
        accounts.append({
            "user_id": u.get("user_id"), "email": u.get("email"), "name": u.get("name"),
            "role": u.get("role", "user"), "created_at": _iso(u.get("created_at")),
            **{k: c.get(k, 0) for k in empty},
            "youtube": {"connected": link["youtube"]["connected"], "title": link["youtube"]["title"]},
            "instagram": {"connected": link["instagram"]["connected"], "username": link["instagram"]["username"]},
        })
    legacy = counts.get("")
    if legacy:  # stories created before per-account ownership was recorded
        accounts.append({"user_id": "", "email": "", "name": "(no owner — legacy)", "role": "legacy",
                         "created_at": "", **{k: legacy.get(k, 0) for k in empty},
                         "youtube": {"connected": False, "title": ""},
                         "instagram": {"connected": False, "username": ""}})
    return accounts


async def _gather_channels():
    channels = []
    async for c in db.channels.find().sort("created_at", 1):
        d = _fix(dict(c))
        d["created_at"] = _iso(d.get("created_at"))
        d["stories"] = await db.stories.count_documents({"channel_id": d["id"]})
        d["published"] = await db.stories.count_documents({"channel_id": d["id"], "status": "published"})
        channels.append(d)
    return channels


async def _owner_yt_stats(stories) -> dict:
    """Live stats for YouTube videos, each fetched with its OWNER's channel credentials."""
    from services import social, social_accounts
    by_owner = {}
    for s in stories:
        vid = ((s.get("publish") or {}).get("youtube") or {}).get("video_id")
        if vid:
            by_owner.setdefault(s.get("owner_id") or "", []).append(vid)
    out = {}
    for owner, vids in by_owner.items():
        tok = await social_accounts.bind_owner(owner)
        try:
            if social.cred_status()["youtube"]:
                out.update(await _yt_stats(vids))
        finally:
            social.unbind(tok)
    return out


async def _gather_published():
    """Published stories with live platform stats. Returns (rows, views, likes, comments)."""
    published, total_views, total_likes, total_comments = [], 0, 0, 0
    stories = await db.stories.find({"$or": [
        {"status": "published"}, {"publish.youtube.video_id": {"$nin": [None, ""]}},
        {"publish.instagram.post_id": {"$nin": [None, ""]}}]}).sort("updated_at", -1).to_list(100)
    stats = await _owner_yt_stats(stories)
    emails = {u["user_id"]: u.get("email", "") async for u in db.users.find({}, {"_id": 0, "user_id": 1, "email": 1})}
    for s in stories:
        pub = s.get("publish") or {}
        yt = pub.get("youtube") or {}
        row = {"id": s.get("id") or str(s["_id"]), "title": s.get("title_english") or s.get("title_hindi", "Untitled"),
               "channel": s.get("channel_id"), "cost": (s.get("cost") or {}).get("total", 0),
               "owner": emails.get(s.get("owner_id") or "", "")}
        if yt.get("video_id"):
            row["url"] = yt.get("url", f"https://www.youtube.com/shorts/{yt['video_id']}")
            row["platform"] = "youtube"
            st = stats.get(yt["video_id"], {})
            row.update(views=st.get("views", 0), likes=st.get("likes", 0), comments=st.get("comments", 0))
        elif pub.get("instagram", {}).get("post_id"):
            row.update(url=pub["instagram"].get("url", ""), platform="instagram",
                       views=0, likes=0, comments=0)
        else:
            row.update(url="", platform="", views=0, likes=0, comments=0)
        total_views += row.get("views", 0) or 0
        total_likes += row.get("likes", 0) or 0
        total_comments += row.get("comments", 0) or 0
        published.append(row)
    return published, total_views, total_likes, total_comments


@admin_router.get("/overview")
async def overview(request: Request):
    await verify_admin(request)

    accounts = await _gather_accounts()
    channels = await _gather_channels()
    published, total_views, total_likes, total_comments = await _gather_published()

    from services import social
    cost_agg = await db.stories.aggregate(
        [{"$group": {"_id": None, "total": {"$sum": "$cost.total"}}}]).to_list(1)
    rpm = float(os.environ.get("YT_RPM_USD", "0.05"))
    # Subscribers of the admin's own linked channel (bound per request).
    ch = await _yt_channel() if social.cred_status()["youtube"] else {}

    return {
        "totals": {
            "accounts": len([a for a in accounts if a["user_id"]]), "channels": len(channels),
            "videos_rendered": sum(a["videos"] for a in accounts),
            "published_stories": sum(a["published"] for a in accounts),
            "yt_published": sum(a["yt_published"] for a in accounts),
            "ig_published": sum(a["ig_published"] for a in accounts),
            "youtube_linked": sum(1 for a in accounts if a["youtube"]["connected"]),
            "instagram_linked": sum(1 for a in accounts if a["instagram"]["connected"]),
            "videos_published": len(published),
            "views": total_views, "likes": total_likes, "comments": total_comments,
            "subscribers": (ch or {}).get("subscribers", 0),
            "est_revenue": round(total_views / 1000 * rpm, 2),
            "api_cost": round((cost_agg[0]["total"] if cost_agg else 0.0), 2),
            "rpm_used": rpm,
        },
        "accounts": accounts,
        "channels": channels,
        "videos": published,
        "youtube_channel": ch or {},
        "notes": "Revenue is an ESTIMATE (views x RPM, set YT_RPM_USD in backend/.env). Exact payouts require YouTube Analytics/AdSense access. Per-video views/likes/comments come live from the YouTube Data API.",
    }


@admin_router.get("/youtube/live")
async def youtube_live(request: Request, refresh: int = 0):
    """Live YouTube channel + per-video analytics from the YouTube Data & Analytics APIs
    (10-minute server-side cache keeps the Data API quota safe)."""
    import time as _t

    from services import social

    admin = await verify_admin(request)
    # Shows the signed-in admin's OWN linked channel; every account has its own.
    if not social.cred_status()["youtube"]:
        raise HTTPException(400, "Your YouTube channel is not connected — connect it in Settings → Integrations")
    cache_key = f"live:{admin['user_id']}"
    if not refresh:
        doc = await db.yt_cache.find_one({"key": cache_key})
        if doc and doc.get("data") and _t.time() - (doc.get("ts") or 0) < 600:
            out = dict(doc["data"])
            out["cached"] = True
            out["age_sec"] = int(_t.time() - doc["ts"])
            return out

    story_by_videoid = {}
    async for s in db.stories.find({"owner_id": admin["user_id"], "publish.youtube.video_id": {"$exists": True, "$ne": ""}}):
        y = (s.get("publish") or {}).get("youtube") or {}
        story_by_videoid[y["video_id"]] = {
            "story_id": s.get("id") or str(s["_id"]), "cost": (s.get("cost") or {}).get("total", 0)}

    data = {"channel": {}, "videos": [], "analytics": {"scope_ok": False}, "cached": False}
    try:
        data["channel"] = await _to_thread(social.yt_channel_info)
        vids = await _to_thread(social.yt_channel_uploads, 30)
    except Exception as e:
        raise HTTPException(502, f"YouTube API error: {str(e)[:200]}")
    for v in vids:
        v.update(story_by_videoid.get(v["video_id"], {}))
    data["videos"] = vids
    try:
        data["analytics"] = await _to_thread(social.yt_analytics_28d)
    except Exception as e:
        data["analytics"] = {"scope_ok": False, "note": str(e)[:180]}

    data["rpm_used"] = float(os.environ.get("YT_RPM_USD", "0.05"))
    data["fetched_at"] = datetime.now(timezone.utc).isoformat()
    await db.yt_cache.update_one(
        {"key": cache_key}, {"$set": {"key": cache_key, "ts": _t.time(), "data": data}}, upsert=True)
    return data


# ---------- access allowlist ----------
class AccessBody(BaseModel):
    email: str


async def _access_state():
    from auth import ALLOWLIST_KEY, _email_set, admin_emails
    doc = await db.settings.find_one({"key": ALLOWLIST_KEY}) or {}
    listed = sorted({e.strip().lower() for e in doc.get("emails", []) if e})
    admins = sorted(admin_emails())
    env_allowed = sorted(_email_set("ALLOWED_EMAILS"))
    allowed = set(listed) | set(admins) | set(env_allowed)
    blocked = []
    async for u in db.users.find({}, {"_id": 0, "email": 1, "name": 1, "created_at": 1}).sort("created_at", -1):
        if (u.get("email") or "").lower() not in allowed:
            blocked.append({"email": u.get("email"), "name": u.get("name"), "created_at": _iso(u.get("created_at"))})
    return {"emails": listed, "admins": admins, "env_allowed": env_allowed, "blocked_accounts": blocked}


@admin_router.get("/access")
async def get_access(request: Request):
    await verify_admin(request)
    return await _access_state()


@admin_router.post("/access")
async def add_access(body: AccessBody, request: Request):
    from auth import ALLOWLIST_KEY, invalidate_allowlist, normalize_email
    admin = await verify_admin(request)
    email = normalize_email(body.email)
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "enter a valid email address")
    await db.settings.update_one({"key": ALLOWLIST_KEY},
                                 {"$addToSet": {"emails": email},
                                  "$set": {"updated_at": datetime.now(timezone.utc), "updated_by": admin.get("email")}},
                                 upsert=True)
    invalidate_allowlist()
    print(f"[access] {admin.get('email')} allowed {email}", flush=True)
    return await _access_state()


@admin_router.delete("/access/{email}")
async def remove_access(email: str, request: Request):
    from auth import ALLOWLIST_KEY, admin_emails, invalidate_allowlist, normalize_email
    admin = await verify_admin(request)
    email = normalize_email(email)
    if email in admin_emails():
        raise HTTPException(400, "admins (ADMIN_EMAILS) always have access")
    await db.settings.update_one({"key": ALLOWLIST_KEY},
                                 {"$pull": {"emails": email},
                                  "$set": {"updated_at": datetime.now(timezone.utc), "updated_by": admin.get("email")}},
                                 upsert=True)
    invalidate_allowlist()
    # Revoke immediately: sign the account out everywhere.
    n = (await db.user_sessions.delete_many({"email": email})).deleted_count
    print(f"[access] {admin.get('email')} removed {email} ({n} sessions revoked)", flush=True)
    return await _access_state()


# ---------- shared video library (owner 2026-10-25): the admin's approved videos for other allowed accounts ----------
class ShareBody(BaseModel):
    email: str


async def _user_by_email(email: str) -> dict:
    from auth import normalize_email
    u = await db.users.find_one({"email": normalize_email(email)}, {"_id": 0, "user_id": 1, "email": 1, "name": 1})
    if not u:
        raise HTTPException(404, "no StoryForge account with that email — the person must sign in once first")
    return u


async def _shared_state():
    doc = await db.settings.find_one({"key": "shared_library"}) or {}
    ids = doc.get("user_ids") or []
    users = [u async for u in db.users.find({"user_id": {"$in": ids}}, {"_id": 0, "user_id": 1, "email": 1, "name": 1})]
    return {"accounts": users}


@admin_router.get("/shared-library")
async def get_shared(request: Request):
    await verify_admin(request)
    return await _shared_state()


@admin_router.post("/shared-library")
async def grant_shared(body: ShareBody, request: Request):
    admin = await verify_admin(request)
    u = await _user_by_email(body.email)
    await db.settings.update_one({"key": "shared_library"}, {"$addToSet": {"user_ids": u["user_id"]},
                                                            "$set": {"updated_at": datetime.now(timezone.utc),
                                                                     "updated_by": admin.get("email")}}, upsert=True)
    print(f"[shared] {admin.get('email')} shared the video library with {u['email']}", flush=True)
    return await _shared_state()


@admin_router.delete("/shared-library/{email}")
async def revoke_shared(email: str, request: Request):
    await verify_admin(request)
    u = await _user_by_email(email)
    await db.settings.update_one({"key": "shared_library"}, {"$pull": {"user_ids": u["user_id"]}})
    return await _shared_state()


class UserYouTubeAppBody(BaseModel):
    client_id: str
    client_secret: str = None


@admin_router.put("/users/{email}/youtube-app")
async def set_user_youtube_app(email: str, body: UserYouTubeAppBody, request: Request):
    """Admin sets an account's own Google OAuth client (its own Google Cloud project) for linking its channel."""
    from services import social_accounts
    await verify_admin(request)
    u = await _user_by_email(email)
    cid = body.client_id.strip()
    if not cid.endswith(".apps.googleusercontent.com"):
        raise HTTPException(400, "a Google OAuth client ID ends with .apps.googleusercontent.com")
    await social_accounts.set_youtube_app(u["user_id"], cid, body.client_secret)
    return {"email": u["email"], **social_accounts.public(await social_accounts.load(u["user_id"]))}
