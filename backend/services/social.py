"""YouTube (Data API v3, OAuth refresh token) & Instagram (Graph API) publishing + comments.

Channel/account credentials are PER STORYFORGE ACCOUNT (see services/social_accounts.py).
The active account's credentials are bound to a ContextVar for each request / job,
so every call below acts on that account's own YouTube channel / Instagram account.
The Google OAuth app (YOUTUBE_CLIENT_ID / SECRET) is shared, app-level config.
"""
import os
import time
from contextvars import ContextVar
from pathlib import Path

import httpx

IG_GRAPH_HOSTS = ("https://graph.instagram.com", "https://graph.facebook.com/v21.0")

_EMPTY = {"yt_refresh": "", "ig_token": "", "ig_user": "", "yt_client_id": "", "yt_client_secret": "",
          "fb_page": "", "fb_token": ""}
FB_GRAPH = "https://graph.facebook.com/v21.0"
FB_RUPLOAD = "https://rupload.facebook.com/video-upload/v21.0"
FB_PAGE_SCOPES = ("pages_show_list", "pages_read_engagement", "pages_manage_posts")
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"


def yt_app(override: dict = None) -> tuple:
    """(client_id, client_secret) of the Google OAuth app: an account's own OAuth client when it has one (owner
    2026-10-25: gokuldham1811's channel is linked through its own Google Cloud client), else the app-wide
    YOUTUBE_CLIENT_ID / SECRET. A refresh token only works with the client that issued it."""
    c = override if override is not None else _active.get()
    if (c.get("yt_client_id") or "").strip() and (c.get("yt_client_secret") or "").strip():
        return c["yt_client_id"].strip(), c["yt_client_secret"].strip()
    return os.environ.get("YOUTUBE_CLIENT_ID", "").strip(), os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
_active: ContextVar = ContextVar("social_creds", default=_EMPTY)


def bind(creds: dict):
    """Bind one account's credentials to the current context. Returns a reset token."""
    return _active.set({k: str((creds or {}).get(k) or "").strip() for k in _EMPTY})


def unbind(token) -> None:
    try:
        _active.reset(token)
    except Exception:
        pass


def _yt_refresh() -> str:
    tok = _active.get()["yt_refresh"]
    if not tok:
        raise RuntimeError("YouTube channel not connected — connect it in Settings → Integrations")
    return tok


def _ig() -> tuple:
    c = _active.get()
    return c["ig_token"], c["ig_user"]


def cred_status():
    c = _active.get()
    oauth_setup = all(yt_app())
    return {
        "youtube": oauth_setup and bool(c["yt_refresh"]),
        "youtube_oauth_setup": oauth_setup,
        "instagram": bool(c["ig_token"] and c["ig_user"]),
        "facebook": bool(c["fb_token"] and c["fb_page"]),
    }


def ig_validate(token: str, user_id: str) -> str:
    last = None
    for base in IG_GRAPH_HOSTS:
        try:
            r = httpx.get(f"{base}/{user_id}", params={"fields": "username", "access_token": token}, timeout=30)
            if r.status_code == 200:
                return r.json().get("username", "connected")
            last = f"{base.rsplit('/', 1)[-1]}: {r.status_code} {r.text[:120]}"
        except Exception as e:
            last = str(e)[:120]
    raise RuntimeError(f"token rejected by Instagram Graph API ({last})")


def youtube_auth_url(redirect_uri: str, state: str = "", app: dict = None) -> str:
    from urllib.parse import quote
    cid = yt_app(app)[0]
    return ("https://accounts.google.com/o/oauth2/v2/auth"
            f"?client_id={cid}&redirect_uri={quote(redirect_uri)}&response_type=code"
            f"&state={quote(state)}"
            "&scope=https://www.googleapis.com/auth/youtube.force-ssl%20"
            "https://www.googleapis.com/auth/yt-analytics.readonly"
            "&access_type=offline&prompt=consent&include_granted_scopes=true")


def drive_app(app: dict = None) -> tuple:
    """(client_id, client_secret) for Google Drive: the dedicated Drive OAuth client (DRIVE_CLIENT_ID / SECRET, owner
    2026-11-21 — its own Cloud project with the Drive callback registered) when set, else the YouTube client."""
    cid, secret = os.environ.get("DRIVE_CLIENT_ID", "").strip(), os.environ.get("DRIVE_CLIENT_SECRET", "").strip()
    return (cid, secret) if cid and secret else yt_app(app)


def drive_auth_url(redirect_uri: str, state: str = "", app: dict = None) -> str:
    from urllib.parse import urlencode
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": drive_app(app)[0], "redirect_uri": redirect_uri, "response_type": "code",
        "state": state, "scope": DRIVE_SCOPE, "access_type": "offline", "prompt": "consent",
    })


def drive_exchange_code(code: str, redirect_uri: str, app: dict = None) -> str:
    cid, secret = drive_app(app)
    with httpx.Client(timeout=60) as client:
        response = client.post("https://oauth2.googleapis.com/token", data={
            "code": code, "client_id": cid, "client_secret": secret,
            "redirect_uri": redirect_uri, "grant_type": "authorization_code"})
        response.raise_for_status()
        token = response.json().get("refresh_token")
    if not token:
        raise RuntimeError("Google did not return a Drive refresh token. Retry consent and approve Drive access.")
    return token


def drive_credentials(refresh_token: str, app: dict):
    from google.oauth2.credentials import Credentials
    cid, secret = drive_app(app)
    return Credentials(token=None, refresh_token=refresh_token, client_id=cid, client_secret=secret,
                       token_uri="https://oauth2.googleapis.com/token", scopes=[DRIVE_SCOPE])


def youtube_exchange_code(code: str, redirect_uri: str, app: dict = None) -> str:
    """Exchange an OAuth code for the authorising account's refresh token (returned, not stored)."""
    cid, secret = yt_app(app)
    with httpx.Client(timeout=60) as client:
        r = client.post("https://oauth2.googleapis.com/token", data={
            "code": code, "client_id": cid,
            "client_secret": secret,
            "redirect_uri": redirect_uri, "grant_type": "authorization_code"})
        r.raise_for_status()
        tok = r.json()
    if not tok.get("refresh_token"):
        raise RuntimeError("no refresh_token returned — revoke the app at myaccount.google.com/permissions and retry with prompt=consent")
    return tok["refresh_token"]


def _yt_client(scopes=None):
    from googleapiclient.discovery import build
    from google.oauth2.credentials import Credentials

    creds = Credentials(
        token=None,
        refresh_token=_yt_refresh(),
        client_id=yt_app()[0],
        client_secret=yt_app()[1],
        token_uri="https://oauth2.googleapis.com/token",
        scopes=scopes or ["https://www.googleapis.com/auth/youtube.force-ssl"],
    )
    return build("youtube", "v3", credentials=creds)


def yt_upload(video_path: Path, title: str, description: str, tags, is_kids: bool,
              thumb_path: Path = None, privacy: str = "public", shorts: bool = True) -> dict:
    from googleapiclient.http import MediaFileUpload

    yt = _yt_client()
    body = {
        "snippet": {"title": title[:100], "description": description[:4900],
                    "tags": [t for t in tags if t][:25], "categoryId": "24"},
        # YouTube's own "altered or synthetic content" disclosure (owner 2026-10-25: no disclosure text in the
        # description) — the flag YouTube enforces for realistic AI-generated video
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": bool(is_kids), "containsSyntheticMedia": True},
    }
    media = MediaFileUpload(str(video_path), chunksize=8 * 1024 * 1024, resumable=True, mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
    video_id = resp["id"]
    if thumb_path and Path(thumb_path).exists():
        try:
            yt.thumbnails().set(videoId=video_id,
                                media_body=MediaFileUpload(str(thumb_path))).execute()
        except Exception as e:
            print(f"[social] thumbnail set failed: {str(e)[:120]}")
    url = f"https://www.youtube.com/shorts/{video_id}" if shorts else f"https://www.youtube.com/watch?v={video_id}"
    return {"video_id": video_id, "url": url}


def yt_list_comments(video_id: str, max_results: int = 50):
    yt = _yt_client()
    resp = yt.commentThreads().list(
        part="snippet", videoId=video_id, maxResults=max_results, order="time").execute()
    out = []
    for item in resp.get("items", []):
        c = item["snippet"]["topLevelComment"]["snippet"]
        out.append({
            "comment_id": item["snippet"]["topLevelComment"]["id"],
            "author": c.get("authorDisplayName", ""),
            "text": c.get("textOriginal", "")[:600],
            "likes": c.get("likeCount", 0),
            "ts": c.get("publishedAt", ""),
        })
    return out


def yt_channel_info() -> dict:
    yt = _yt_client()
    r = yt.channels().list(part="snippet,statistics", mine=True).execute()
    items = r.get("items", [])
    if not items:
        return {}
    st = items[0].get("statistics", {})
    return {"channel_id": items[0]["id"], "title": items[0]["snippet"].get("title", ""),
            "subscribers": int(st.get("subscriberCount", 0) or 0),
            "total_views": int(st.get("viewCount", 0) or 0),
            "videos": int(st.get("videoCount", 0) or 0)}


def yt_video_stats(video_ids) -> dict:
    if not video_ids:
        return {}
    yt = _yt_client()
    out = {}
    for i in range(0, len(video_ids), 50):
        chunk = video_ids[i:i + 50]
        r = yt.videos().list(part="statistics", ids=",".join(chunk)).execute()
        for it in r.get("items", []):
            s = it.get("statistics", {})
            out[it["id"]] = {"views": int(s.get("viewCount", 0) or 0),
                             "likes": int(s.get("likeCount", 0) or 0),
                             "comments": int(s.get("commentCount", 0) or 0)}
    return out


def yt_reply(comment_id: str, text: str) -> str:
    yt = _yt_client()
    r = yt.comments().insert(part="snippet", body={
        "snippet": {"parentId": comment_id, "textOriginal": text[:900]}}).execute()
    return r["id"]


# ---------- Instagram ----------
def ig_publish(video_url: str, caption: str, thumb_url: str = None) -> dict:
    tok, uid = _ig()
    if not tok or not uid:
        raise RuntimeError("Instagram not connected — add credentials in Settings → Integrations")
    graph = IG_GRAPH_HOSTS[1]
    with httpx.Client(timeout=60) as client:
        data = {"media_type": "REELS", "video_url": video_url, "caption": caption[:2200],
                "access_token": tok}
        if thumb_url:  # a Reel's cover image is "cover_url" (thumb_url is not a Reels field; 2026-11-28)
            data["cover_url"] = thumb_url
        r = client.post(f"{graph}/{uid}/media", data=data)
        r.raise_for_status()
        creation_id = r.json()["id"]
        for _ in range(60):
            s = client.get(f"{graph}/{creation_id}?fields=status_code&access_token={tok}").json()
            if s.get("status_code") == "FINISHED":
                break
            if s.get("status_code") == "ERROR":
                raise RuntimeError(f"IG processing failed: {s}")
            time.sleep(4)
        pub = client.post(f"{graph}/{uid}/media_publish",
                          data={"creation_id": creation_id, "access_token": tok})
        pub.raise_for_status()
        post_id = pub.json()["id"]
    return {"post_id": post_id, "url": f"https://www.instagram.com/reel/{post_id}/"}


def ig_list_comments(max_media: int = 5):
    tok, uid = _ig()
    if not tok or not uid:
        raise RuntimeError("Instagram not connected")
    graph = IG_GRAPH_HOSTS[1]
    out = []
    with httpx.Client(timeout=60) as client:
        medias = client.get(f"{graph}/{uid}/media?fields=id&limit={max_media}&access_token={tok}").json()
        for m in medias.get("data", []):
            cs = client.get(f"{graph}/{m['id']}/comments?fields=id,text,timestamp,username&access_token={tok}").json()
            for c in cs.get("data", []):
                out.append({"comment_id": c["id"], "author": c.get("username", ""),
                            "text": c.get("text", "")[:600], "likes": 0,
                            "ts": c.get("timestamp", ""), "video_id": m["id"]})
    return out


def ig_reply(comment_id: str, text: str) -> str:
    tok, _ = _ig()
    if not tok:
        raise RuntimeError("Instagram not connected")
    graph = IG_GRAPH_HOSTS[1]
    with httpx.Client(timeout=60) as client:
        r = client.post(f"{graph}/{comment_id}/replies",
                        data={"message": text[:900], "access_token": tok})
        r.raise_for_status()
        return r.json().get("id", "")


# ---------- Facebook Page (the Page linked to the Instagram account) ----------
def _fb_error(r) -> str:
    try:
        e = r.json().get("error") or {}
        return f"{r.status_code} {e.get('message') or r.text[:160]}"
    except Exception:
        return f"{r.status_code} {r.text[:160]}"


def fb_find_page(token: str, ig_user_id: str = "", page_id: str = "") -> dict:
    """Resolve the Facebook Page to publish to and its Page access token.

    `token` is a Facebook user token (the same Meta login used for Instagram, generated with the Page permissions
    pages_show_list + pages_read_engagement + pages_manage_posts) or a Page token. The Page is the one given by
    `page_id`, else the one whose linked Instagram account is `ig_user_id`, else the only Page the token manages.
    A Page token taken from a long-lived user token does not expire."""
    token, ig_user_id, page_id = (token or "").strip(), (ig_user_id or "").strip(), (page_id or "").strip()
    with httpx.Client(timeout=30) as client:
        r = client.get(f"{FB_GRAPH}/me/accounts", params={
            "fields": "id,name,access_token,tasks,instagram_business_account", "limit": 100, "access_token": token})
        pages = r.json().get("data", []) if r.status_code == 200 else []
        pick = None
        if page_id:
            pick = next((pg for pg in pages if pg.get("id") == page_id), None)
        elif ig_user_id:
            pick = next((pg for pg in pages if (pg.get("instagram_business_account") or {}).get("id") == ig_user_id), None)
        if not pick and not page_id and len(pages) == 1:
            pick = pages[0]
        if pick and pick.get("access_token"):
            return {"page_id": pick["id"], "name": pick.get("name", ""), "page_token": pick["access_token"]}
        # The token may itself be a Page token (/me is then the Page)
        me = client.get(f"{FB_GRAPH}/me", params={"fields": "id,name,instagram_business_account", "access_token": token})
        if me.status_code == 200 and (me.json().get("instagram_business_account") or page_id == me.json().get("id")):
            j = me.json()
            if not page_id or page_id == j.get("id"):
                return {"page_id": j["id"], "name": j.get("name", ""), "page_token": token}
    if r.status_code != 200:
        raise RuntimeError(f"Facebook rejected the token ({_fb_error(r)})")
    if not pages:
        raise RuntimeError("this token manages no Facebook Page — regenerate it with the permissions "
                           + ", ".join(FB_PAGE_SCOPES) + " and select the Page linked to your Instagram account")
    names = ", ".join(f"{pg.get('name')} ({pg.get('id')})" for pg in pages[:10])
    raise RuntimeError(f"could not tell which Page to use — enter the Page ID. Pages on this token: {names}")


def fb_validate(page_id: str, page_token: str) -> str:
    r = httpx.get(f"{FB_GRAPH}/{page_id}", params={"fields": "name", "access_token": page_token}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"Facebook Page token rejected ({_fb_error(r)})")
    return r.json().get("name", "connected")


def _fb():
    c = _active.get()
    if not c["fb_token"] or not c["fb_page"]:
        raise RuntimeError("Facebook Page not connected — connect it in Settings → Integrations")
    return c["fb_page"], c["fb_token"]


def fb_publish(video_url: str, description: str, title: str = "", reel: bool = True) -> dict:
    """Publish a video to the connected Facebook Page from a public URL.

    reel=True uses the Reels API (9:16, 3-90 s); otherwise a regular Page video post. Facebook fetches the file
    itself, the same as Instagram (expiring signed link)."""
    page, tok = _fb()
    with httpx.Client(timeout=120) as client:
        if not reel:
            r = client.post(f"{FB_GRAPH}/{page}/videos", data={
                "file_url": video_url, "description": description[:5000], "title": title[:250], "access_token": tok})
            if r.status_code != 200:
                raise RuntimeError(f"Facebook video upload failed ({_fb_error(r)})")
            vid = r.json()["id"]
            return {"post_id": vid, "url": f"https://www.facebook.com/{page}/videos/{vid}/", "kind": "video"}

        r = client.post(f"{FB_GRAPH}/{page}/video_reels", data={"upload_phase": "start", "access_token": tok})
        if r.status_code != 200:
            raise RuntimeError(f"Facebook Reel start failed ({_fb_error(r)})")
        vid = r.json()["video_id"]
        up = client.post(f"{FB_RUPLOAD}/{vid}", headers={"Authorization": f"OAuth {tok}", "file_url": video_url})
        if up.status_code != 200 or not up.json().get("success", True):
            raise RuntimeError(f"Facebook Reel upload failed ({_fb_error(up)})")
        fin = client.post(f"{FB_GRAPH}/{page}/video_reels", data={
            "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
            "description": description[:2200], "title": title[:250], "access_token": tok})
        if fin.status_code != 200 or not fin.json().get("success", True):
            raise RuntimeError(f"Facebook Reel publish failed ({_fb_error(fin)})")
        for _ in range(90):  # Facebook processes the Reel after "finish"; surface a processing error
            st = client.get(f"{FB_GRAPH}/{vid}", params={"fields": "status", "access_token": tok}).json().get("status") or {}
            if st.get("video_status") == "error" or (st.get("processing_phase") or {}).get("status") == "error":
                raise RuntimeError(f"Facebook Reel processing failed: {str(st)[:300]}")
            if (st.get("publishing_phase") or {}).get("status") == "complete" or st.get("video_status") == "ready":
                break
            time.sleep(5)
    return {"post_id": vid, "url": f"https://www.facebook.com/reel/{vid}", "kind": "reel"}


# ---------- Live YouTube analytics ----------
YT_ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"


def yt_video_details(video_ids) -> dict:
    yt = _yt_client()
    out = {}
    for i in range(0, len(video_ids), 50):
        chunk = video_ids[i:i + 50]
        r = yt.videos().list(part="snippet,statistics,contentDetails", id=",".join(chunk)).execute()
        for it in r.get("items", []):
            s, st = it.get("snippet", {}), it.get("statistics", {})
            out[it["id"]] = {
                "video_id": it["id"], "title": s.get("title", ""),
                "published_at": (s.get("publishedAt", "") or "")[:10],
                "thumbnail": (s.get("thumbnails", {}).get("medium", {}) or {}).get("url", ""),
                "views": int(st.get("viewCount", 0) or 0),
                "likes": int(st.get("likeCount", 0) or 0),
                "comments": int(st.get("commentCount", 0) or 0)}
    return out


def yt_channel_uploads(limit: int = 30) -> list:
    """Most recent channel uploads with live statistics, newest first."""
    yt = _yt_client()
    ch = yt.channels().list(part="contentDetails", mine=True).execute()
    items = ch.get("items", [])
    if not items:
        return []
    uploads = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, token = [], None
    while len(ids) < limit:
        r = yt.playlistItems().list(
            part="contentDetails", playlistId=uploads,
            maxResults=min(50, limit - len(ids)), pageToken=token).execute()
        for it in r.get("items", []):
            vid = it["contentDetails"]["videoId"]
            if vid not in ids:
                ids.append(vid)
        token = r.get("nextPageToken")
        if not token:
            break
    if not ids:
        return []
    details = yt_video_details(ids)
    return [details[v] for v in ids if v in details]


def yt_analytics_28d(days: int = 28) -> dict:
    """Watch-time analytics from the YouTube Analytics API (needs the yt-analytics scope
    granted during OAuth — reconnect to add it). Raises on 403/missing scope."""
    from datetime import datetime, timedelta, timezone as _tz

    from googleapiclient.discovery import build
    from google.oauth2.credentials import Credentials

    creds = Credentials(
        token=None, refresh_token=_yt_refresh(),
        client_id=yt_app()[0],
        client_secret=yt_app()[1],
        token_uri="https://oauth2.googleapis.com/token", scopes=[YT_ANALYTICS_SCOPE])
    yt = build("youtubeAnalytics", "v2", credentials=creds)
    end = datetime.now(_tz.utc).date()
    start = end - timedelta(days=days - 1)
    out = {"scope_ok": True, "days": days}
    r = yt.reports().query(
        ids="channel==MINE", startDate=start.isoformat(), endDate=end.isoformat(),
        metrics="views,estimatedMinutesWatched,averageViewDuration,subscribersGained,subscribersLost").execute()
    rows = r.get("rows", [])
    if rows:
        views, watch_min = sum(row[0] for row in rows), sum(row[1] for row in rows)
        out.update({
            "views_28d": views, "watch_minutes_28d": watch_min,
            "subs_gained_28d": sum(row[3] for row in rows),
            "subs_lost_28d": sum(row[4] for row in rows),
            "avg_view_duration_sec": round(watch_min * 60 / views, 1) if views else 0})
    trend = yt.reports().query(
        ids="channel==MINE", startDate=start.isoformat(), endDate=end.isoformat(),
        metrics="views", dimensions="day").execute()
    out["trend"] = [{"date": row[0], "views": row[1]} for row in trend.get("rows", [])]
    return out
