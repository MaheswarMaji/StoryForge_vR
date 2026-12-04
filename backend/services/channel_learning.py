"""Channel learning — the channel improves itself from its own YouTube numbers (owner 2026-11-12: "analyse them and
set-up an automated self-improving system that works on improvement based on analytics, viewership, retention, likes &
comments on each uploaded video and continuously strives to make the channel most liked & subscribed").

collect()  daily: every uploaded video (story ↔ video id from publish / publish_by) — views, likes, comments and the
           comment texts (YouTube Data API); when the YouTube Analytics API is enabled on the account's Google Cloud
           project also watch time, average % viewed, subscribers gained and the retention curve, whose biggest drops
           are mapped to the scene (and its narration) where viewers left. Snapshots: db.yt_video_stats.
learn()    when enough videos are old enough: Gemini compares the videos on topic, title, hook, length, upload time and
           retention drops and writes a short PLAYBOOK — every rule cites its evidence and a confidence; plus one
           experiment to try next (so the channel keeps exploring, not only repeating). db.settings channel_playbook.
prompt_block(areas)  the playbook as prompt text for the topic planner, the script writer and the title writer.
tick()     from the autopilot tick: collect once a day, learn when new evidence exists (≥2 newly matured videos or a
           week), a weekly Telegram report to the owner.

Never changes a published video (title, thumbnail) on its own: those are public; it improves the NEXT videos.
"""
import asyncio
import datetime
import fcntl
import json
import os
import re
import shutil
import subprocess

from db import db
from models import utcnow
from services.ocr import MEDIA_ROOT

MIN_VIDEOS = int(os.environ.get("LEARN_MIN_VIDEOS", "5"))
MIN_AGE_DAYS = float(os.environ.get("LEARN_MIN_AGE_DAYS", "3"))
AREAS = ("topic", "title", "thumbnail", "hook", "script", "length", "upload_time")


def _ist(dt: datetime.datetime) -> datetime.datetime:
    return dt + datetime.timedelta(hours=5, minutes=30)


async def _uploads() -> list:
    """[(owner_id, story, video_id, published_at)] for every story uploaded to YouTube."""
    out = []
    async for s in db.stories.find({"$or": [{"publish.youtube.video_id": {"$exists": True}},
                                            {"publish_by": {"$exists": True}}]}):
        recs = []
        if ((s.get("publish") or {}).get("youtube") or {}).get("video_id"):
            recs.append((s.get("owner_id") or "", s["publish"]["youtube"]))
        for pub, plats in (s.get("publish_by") or {}).items():
            if ((plats or {}).get("youtube") or {}).get("video_id"):
                recs.append((pub, plats["youtube"]))
        for owner, rec in recs:
            try:
                at = datetime.datetime.fromisoformat(str(rec.get("published_at"))[:26].replace("Z", ""))
            except ValueError:
                at = None
            out.append((owner, s, rec["video_id"], at))
    return out


def _duration_s(iso: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    return (int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)) if m else 0


def _data_stats(ids: list) -> dict:
    from services import social
    yt = social._yt_client()
    out = {}
    for i in range(0, len(ids), 50):
        r = yt.videos().list(part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50])).execute()
        for it in r.get("items", []):
            st, sn = it.get("statistics", {}), it.get("snippet", {})
            out[it["id"]] = {"views": int(st.get("viewCount", 0) or 0), "likes": int(st.get("likeCount", 0) or 0),
                             "comments": int(st.get("commentCount", 0) or 0), "title": sn.get("title", ""),
                             "duration_s": _duration_s(it.get("contentDetails", {}).get("duration", ""))}
    return out


def _comments(video_id: str, n: int = 20) -> list:
    from services import social
    try:
        r = social._yt_client().commentThreads().list(part="snippet", videoId=video_id, maxResults=n,
                                                      order="relevance", textFormat="plainText").execute()
    except Exception:
        return []
    return [str(((it.get("snippet") or {}).get("topLevelComment") or {}).get("snippet", {}).get("textDisplay", ""))[:300]
            for it in r.get("items", [])]


def _analytics_client():
    from googleapiclient.discovery import build
    from google.oauth2.credentials import Credentials
    from services import social
    creds = Credentials(token=None, refresh_token=social._yt_refresh(), client_id=social.yt_app()[0],
                        client_secret=social.yt_app()[1], token_uri="https://oauth2.googleapis.com/token",
                        scopes=[social.YT_ANALYTICS_SCOPE])
    return build("youtubeAnalytics", "v2", credentials=creds)


def _analytics(video_id: str, published: datetime.date) -> dict:
    """Per-video watch time, % viewed, subscribers gained, shares and the retention curve. Raises when the API is off."""
    yta = _analytics_client()
    start, end = published.isoformat(), datetime.date.today().isoformat()
    r = yta.reports().query(ids="channel==MINE", startDate=start, endDate=end, filters=f"video=={video_id}",
                            metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,"
                                    "subscribersGained,shares").execute()
    row = (r.get("rows") or [[0, 0, 0, 0, 0, 0]])[0]
    out = {"a_views": row[0], "watch_minutes": row[1], "avg_view_s": row[2], "avg_view_pct": row[3],
           "subs_gained": row[4], "shares": row[5]}
    try:
        c = yta.reports().query(ids="channel==MINE", startDate=start, endDate=end, dimensions="elapsedVideoTimeRatio",
                                metrics="audienceWatchRatio", filters=f"video=={video_id};audienceType==ORGANIC").execute()
        out["retention"] = [[float(a), float(b)] for a, b in (c.get("rows") or [])]
    except Exception as e:  # too few views for a curve is normal on a new video
        out["retention_note"] = str(e)[:120]
    return out


def _probe_s(path) -> float:
    """Clip length in seconds. Raises when it cannot be read: a failed probe once counted as 0 s, which put every scene
    at second 0 and blamed every drop on the last scene (media.ffprobe_duration guesses 10 s — not usable here)."""
    exe = shutil.which("ffprobe") or os.path.expanduser("~/studio/bin/ffprobe")
    r = subprocess.run([exe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
                       capture_output=True, text=True, timeout=30, check=True)
    d = float(r.stdout.strip())
    if d <= 0:
        raise ValueError(f"no length: {path}")
    return d


def _scene_starts(story: dict, transition: float, video_s: float) -> tuple:
    """([(scene index, start second)], second where the last scene ends) in the uploaded video — scenes overlap by the
    dissolve; the ending (tagline, end card) follows. ([], 0.0) when the clips on disk cannot give the upload's timing."""
    from services.limits import render_chunks
    from services.shorts_cut import timeline
    durations = {}
    try:
        for i, c in enumerate(render_chunks(story)):
            if not c.get("excluded"):
                durations[i] = _probe_s(MEDIA_ROOT / "clips" / story["_id"] / f"{i:02d}.mp4")
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"[channel] scene timing unavailable for {story['_id']}: {str(e)[:160]}", flush=True)
        return [], 0.0
    tl = timeline(story, durations, transition)
    ending = float((story.get("media") or {}).get("outro_sec") or 3.2)
    if not tl or not -1.5 <= video_s - tl[-1]["end"] <= ending + 3:  # re-made since the upload: not this video
        print(f"[channel] scene timing for {story['_id']} does not match the uploaded video", flush=True)
        return [], 0.0
    return [(x["i"], x["start"]) for x in tl], tl[-1]["end"]


def drops(curve: list, duration_s: float, starts: list, chunks: list, top: int = 3, end: float = 0.0) -> list:
    """The biggest falls of the retention curve, mapped to the scene (and its narration) where they happen. scene is
    None when the timing is unknown or the fall is in the ending after the last scene (end)."""
    if len(curve) < 3 or not duration_s:
        return []
    falls = []
    for (r0, w0), (r1, w1) in zip(curve, curve[1:]):
        if r0 >= 0.02 and w1 < w0:  # the first 2 % (scroll-past) is the hook's job, judged separately
            falls.append((w0 - w1, r1))
    out = []
    for fall, ratio in sorted(falls, reverse=True)[:top]:
        sec = ratio * duration_s
        row = {"at_s": round(sec, 1), "scene": None, "fall": round(fall, 3), "narration": ""}
        if end and sec >= end:
            row["part"] = "ending"
        elif starts:
            scene = max((i for i, s in starts if s <= sec), default=starts[0][0])
            row["scene"] = scene + 1
            row["narration"] = str((chunks[scene] if scene < len(chunks) else {}).get("voiceover") or "")[:90]
        out.append(row)
    return out


async def video_drops(story: dict, curve: list, duration_s: float) -> list:
    import pipeline
    from services import render_opts
    channel = await db.channels.find_one({"_id": story.get("channel_id")}) or {}
    transition = pipeline._transition(render_opts.resolve(story, channel))
    starts, end = await asyncio.to_thread(_scene_starts, story, transition, duration_s)
    return drops(curve, duration_s, starts, (story.get("script") or {}).get("chunks") or [], end=end)


async def collect() -> dict:
    """One snapshot per uploaded video (see module doc)."""
    from services import social, social_accounts
    ups = await _uploads()
    by_owner = {}
    for owner, s, vid, at in ups:
        by_owner.setdefault(owner, []).append((s, vid, at))
    done, analytics_on, analytics_err = 0, None, ""
    for owner, items in by_owner.items():
        tok = await social_accounts.bind_owner(owner)
        try:
            stats = await asyncio.to_thread(_data_stats, [v for _, v, _ in items])
            for s, vid, at in items:
                st = dict(stats.get(vid) or {})
                if not st:
                    continue
                st["comment_texts"] = await asyncio.to_thread(_comments, vid) if st.get("comments") else []
                if analytics_on is not False and at:
                    try:
                        st.update(await asyncio.to_thread(_analytics, vid, at.date()))
                        analytics_on = True
                    except Exception as e:
                        analytics_on, analytics_err = False, str(e)[:300]
                if st.get("retention"):
                    st["drops"] = await video_drops(s, st["retention"], st.get("duration_s") or 0)
                age = (utcnow().replace(tzinfo=None) - at).total_seconds() / 86400 if at else None
                snap = {"video_id": vid, "story_id": s["_id"], "owner": owner, "day": datetime.date.today().isoformat(),
                        "age_days": round(age, 2) if age is not None else None, "at": utcnow(), **st}
                await db.yt_video_stats.update_one({"_id": f"{vid}:{snap['day']}"}, {"$set": snap}, upsert=True)
                await db.stories.update_one({"_id": s["_id"]}, {"$set": {"media.youtube_stats": {
                    k: v for k, v in snap.items() if k not in ("comment_texts", "retention")}}})
                done += 1
        except Exception as e:
            print(f"[channel] collect for {owner} failed: {str(e)[:200]}", flush=True)
        finally:
            social.unbind(tok)
    await db.settings.update_one({"key": "channel_learning"}, {"$set": {
        "last_collect": utcnow(), "videos": done, "analytics_enabled": bool(analytics_on),
        "analytics_error": analytics_err}}, upsert=True)
    print(f"[channel] collected {done} video(s); analytics {'on' if analytics_on else 'off: ' + analytics_err[:80]}", flush=True)
    return {"videos": done, "analytics": bool(analytics_on), "analytics_error": analytics_err}


def _features(s: dict, st: dict, at) -> dict:
    meta = s.get("metadata") or {}
    title = st.get("title") or meta.get("title") or ""
    chunks = (s.get("script") or {}).get("chunks") or []
    vs = (s.get("script") or {}).get("viral_score") or {}
    return {"title": title, "title_has_english": bool(re.search(r"[A-Za-z]{3,}", title)),
            "title_has_hindi": bool(re.search(r"[ऀ-ॿ]", title)), "title_question": "?" in title,
            "title_emoji": bool(re.search(r"[\U0001F300-\U0001FAFF]", title)),
            "topic": s.get("title_english"), "source": s.get("topic_source") or s.get("category") or "",
            "hook": str((chunks[0] if chunks else {}).get("voiceover") or "")[:160],
            "scenes": len(chunks), "duration_s": st.get("duration_s"),
            "format": (s.get("media") or {}).get("aspect") or "",
            "published_ist": _ist(at).strftime("%a %H:%M") if at else "",
            "virality_v2": vs.get("total"), "playbook_version": s.get("channel_playbook_version")}


async def learn(force: bool = False) -> dict:
    """Write the playbook from the matured videos' latest numbers (see module doc)."""
    from services import director
    rows = []
    for owner, s, vid, at in await _uploads():
        snap = await db.yt_video_stats.find_one({"video_id": vid}, sort=[("at", -1)])
        if not snap or (snap.get("age_days") or 0) < MIN_AGE_DAYS:
            continue
        views = snap.get("views") or 0
        rows.append({"video": vid, **_features(s, snap, at), "age_days": snap.get("age_days"), "views": views,
                     "views_per_day": round(views / max(1.0, snap.get("age_days") or 1), 1),
                     "likes_per_100_views": round(100 * (snap.get("likes") or 0) / views, 2) if views else 0,
                     "comments": snap.get("comments"), "comment_texts": (snap.get("comment_texts") or [])[:5],
                     **{k: snap.get(k) for k in ("avg_view_pct", "avg_view_s", "subs_gained", "shares", "drops") if k in snap}})
    if len(rows) < MIN_VIDEOS and not force:
        return {"skipped": f"{len(rows)} matured video(s), {MIN_VIDEOS} needed"}
    old = (await db.settings.find_one({"key": "channel_playbook"})) or {}
    total = sum(r["views"] for r in rows)
    prompt = (
        "You are the growth analyst of a Hindi mythology YouTube channel (devotional retellings from the Puranas, "
        "Ramayana and Mahabharata; Shorts and longer videos). Goal: the most liked and most subscribed channel in its "
        "niche — through better topics, titles, hooks and storytelling, never through clickbait that the video does "
        "not deliver, never through misinformation about the scriptures.\n\n"
        f"PER-VIDEO RESULTS ({len(rows)} videos, {total} views in total):\n{json.dumps(rows, ensure_ascii=False, default=str)}\n\n"
        f"OWNER'S FIXED RULES (never contradict, never repeat them as your own rules): "
        f"{json.dumps(old.get('owner_rules') or [], ensure_ascii=False, default=str)[:1500]}\n"
        f"CURRENT PLAYBOOK (v{old.get('version', 0)}): {json.dumps(old.get('rules') or [], ensure_ascii=False, default=str)[:3000]}\n"
        f"LAST EXPERIMENT: {json.dumps(old.get('experiment') or {}, ensure_ascii=False, default=str)}\n\n"
        "Compare the videos: which topics, title styles (language mix, question, emoji, length), hooks, lengths, upload "
        "times and storytelling choices go with more views per day, more likes per 100 views, better retention (% viewed, "
        "the scenes where viewers left) and subscribers. Judge honestly: with few videos and few views most differences "
        "are noise — then say so and use confidence \"low\". Keep a rule of the current playbook unless the numbers now "
        "contradict it. Judge whether the last experiment helped.\n"
        "Return ONLY JSON: {\"summary\": \"3-5 sentences, plain words, what the numbers say\", "
        "\"rules\": [{\"area\": \"topic|title|thumbnail|hook|script|length|upload_time\", \"rule\": \"one concrete "
        "instruction for the next videos\", \"evidence\": \"the videos and numbers behind it\", "
        "\"confidence\": \"low|medium|high\"}] (at most 10), "
        "\"experiment\": {\"area\": \"…\", \"try\": \"one concrete change to test on the next videos\", "
        "\"why\": \"…\", \"measure\": \"which number will show if it worked\"}, "
        "\"last_experiment_result\": \"helped|no clear effect|hurt|not tested yet\"}")
    try:
        data = await director.ask(prompt, local_session="channel-learn", require_cloud=True, local=False)
    except director.CloudUnavailable:
        return {"skipped": "Gemini unavailable — next tick"}
    rules = []
    for r in (data.get("rules") or [])[:10]:
        if not isinstance(r, dict) or r.get("area") not in AREAS:
            continue
        rule, ev = str(r.get("rule") or "").strip()[:240], str(r.get("evidence") or "").strip()[:300]
        if rule and ev:
            rules.append({"area": r["area"], "rule": rule, "evidence": ev,
                          "confidence": r.get("confidence") if r.get("confidence") in ("low", "medium", "high") else "low"})
    exp = data.get("experiment") if isinstance(data.get("experiment"), dict) else {}
    exp = {k: str(exp.get(k) or "")[:240] for k in ("area", "try", "why", "measure")} if exp.get("try") else {}
    book = {"version": int(old.get("version") or 0) + 1, "rules": rules, "experiment": exp,
            "summary": str(data.get("summary") or "")[:900], "last_experiment_result": str(data.get("last_experiment_result") or "")[:60],
            "based_on": {"videos": len(rows), "views": total}, "at": utcnow()}
    await db.channel_playbook_history.insert_one({**book, "_id": f"v{book['version']}"})
    await db.settings.update_one({"key": "channel_playbook"}, {"$set": book}, upsert=True)
    print(f"[channel] playbook v{book['version']}: {len(rules)} rule(s) from {len(rows)} videos", flush=True)
    return book


async def prompt_block(areas: tuple) -> str:
    """The playbook rules for these areas as prompt text ('' when none)."""
    book = (await db.settings.find_one({"key": "channel_playbook"})) or {}
    rules = [r for r in book.get("rules") or [] if r.get("area") in areas]
    owner = [r for r in book.get("owner_rules") or [] if r.get("area") in areas]
    exp = book.get("experiment") or {}
    if not rules and not owner and not (exp.get("area") in areas):
        return ""
    lines = [f"- [{r['area']}, the owner's rule — always] {r['rule']}" for r in owner]
    lines += [f"- [{r['area']}, {r['confidence']} confidence] {r['rule']}" for r in rules]
    if exp.get("area") in areas and exp.get("try"):
        lines.append(f"- [experiment] {exp['try']}")
    return ("\nCHANNEL LEARNINGS (from this channel's own YouTube results — follow the medium/high-confidence ones, lean "
            "towards the low-confidence ones; never at the cost of faithfulness to the source):\n" + "\n".join(lines) + "\n")


async def current_version() -> int:
    return int(((await db.settings.find_one({"key": "channel_playbook"})) or {}).get("version") or 0)


def _tg(text: str):
    try:
        import health
        health.telegram(text)
    except Exception:
        pass


async def tick() -> dict:
    """Autopilot hook: collect daily, learn on new evidence, a weekly report."""
    st = (await db.settings.find_one({"key": "channel_learning"})) or {}
    now = utcnow().replace(tzinfo=None)
    age = lambda k: (now - st[k].replace(tzinfo=None)).total_seconds() / 3600 if st.get(k) else 1e9
    out = {}
    if age("last_collect") >= 20:
        out["collect"] = await collect()
        st = (await db.settings.find_one({"key": "channel_learning"})) or {}
    matured = await db.yt_video_stats.distinct("video_id", {"age_days": {"$gte": MIN_AGE_DAYS}})
    if (len(matured) >= int(st.get("learned_on") or 0) + 2 or (age("last_learn") >= 24 * 7 and matured)) \
            and age("last_learn_try") >= 6:
        await db.settings.update_one({"key": "channel_learning"}, {"$set": {"last_learn_try": utcnow()}})
        book = await learn()
        out["learn"] = {k: book.get(k) for k in ("version", "skipped")}
        if book.get("version"):
            await db.settings.update_one({"key": "channel_learning"}, {"$set": {"last_learn": utcnow(),
                                                                                 "learned_on": len(matured)}})
    if age("last_report") >= 24 * 7:
        await report()
        await db.settings.update_one({"key": "channel_learning"}, {"$set": {"last_report": utcnow()}})
    return out


async def report():
    """Weekly Telegram: the channel's numbers and what the playbook says."""
    st = (await db.settings.find_one({"key": "channel_learning"})) or {}
    book = (await db.settings.find_one({"key": "channel_playbook"})) or {}
    rows = []
    for owner, s, vid, at in await _uploads():
        snap = await db.yt_video_stats.find_one({"video_id": vid}, sort=[("at", -1)]) or {}
        rows.append((snap.get("views") or 0, snap.get("likes") or 0, snap.get("subs_gained"), snap.get("title") or s.get("title_english")))
    rows.sort(reverse=True)
    lines = [f"• {v} views · {lk} likes" + (f" · +{sg} subs" if sg is not None else "") + f" — {str(t)[:50]}"
             for v, lk, sg, t in rows[:8]]
    msg = (f"📈 Channel weekly ({len(rows)} videos, {sum(r[0] for r in rows)} views)\n" + "\n".join(lines)
           + (f"\n\nPlaybook v{book.get('version')}: {book.get('summary', '')[:500]}" if book.get("version") else
              "\n\nPlaybook: not enough matured videos yet")
           + ("" if st.get("analytics_enabled") else "\n\n⚠️ Retention/subscriber data off: enable the YouTube Analytics "
              "API in the Google Cloud project (see OWNER_TODO)."))
    _tg(msg)


LOCK = MEDIA_ROOT.parent / "channel_learning.lock"


def spawn():
    """Start tick() in a detached process unless one is running (the autopilot tick must never wait on YouTube or
    Gemini). The child holds an exclusive lock for its whole run."""
    import sys
    try:
        with open(LOCK, "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f, fcntl.LOCK_UN)
    except BlockingIOError:
        return False  # a learning run is still going
    backend = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    log = open(os.path.expanduser("~/logs/storyforge-channel.log"), "a")
    subprocess.Popen([sys.executable, "-m", "services.channel_learning"], cwd=backend, stdout=log, stderr=log,
                     start_new_session=True, env={**os.environ, "PYTHONPATH": backend})
    return True


async def _main():
    with open(LOCK, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        print(f"[channel] {datetime.datetime.now():%m-%d %H:%M} {await tick()}", flush=True)


if __name__ == "__main__":
    import dotenv
    dotenv.load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
    asyncio.run(_main())
