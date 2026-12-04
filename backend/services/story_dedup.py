"""Never make the same story twice (owner 2026-11-28: "Once a story is approved or already produced, the same story will
not be repeated. Yajati story is repeated").

The Yayati–Devayani–Sharmishta–Puru episode was made on 2026-10-25 (approved, uploaded), then planned again by the
autopilot on 10-26 ("The Curse of Sukracharya's Churning", script_ready) and 11-07 ("The Legend of Yayati and
Sharmishta", rendered to needs_rework), and found again in the Bhagavatam book on 11-28 ("Yayati's Old Age"). The only
guard was a hint in the topic prompt (the last 80 titles), which the model did not follow, and new titles hid the repeat.

find_duplicate(story) compares a story with the channel's PRODUCED stories (approved / published, or any with a final
video), never with itself, its own series parts, its 9:16 Short or its language versions:
  1. near-identical English title (generic words removed) → duplicate, no model call;
  2. otherwise the produced stories that share a name with it go to one judge call (local model, temperature 0, free):
     "the same episode retold, even under another title?" — a different episode with the same characters is not one.
The judge is asked before scripting and for planned topics; the verdict is saved on the story (dedup.against = the
produced ids it was checked against), and the prepare / render checks use only the title rule and that saved verdict. A story with allow_duplicate: true is never checked.
block_if_duplicate archives a duplicate (status archived, duplicate_of) and reports it on Telegram.
"""
import asyncio
import os
import re
from difflib import SequenceMatcher

from db import db
from models import utcnow

GENERIC = set("""the of and a an in on to from for by at with as is was his her their its who how why when what that this
king queen prince princess sage rishi lord god goddess demon story tale legend curse cursed sacrifice description praise
old age victory marriage second first third great divine boon test return birth death war battle son daughter wife
husband devotion devotee penance tapas yajna conquest hunting forest kingdom journey secret power lesson wisdom pride
fall rise end beginning brave true truth holy sacred mighty young youth wise srimad shrimad bhagavatam bhagavata
canto part purana mahabharata ramayana episode chapter parva""".split())
PRODUCED_STATUSES = ("approved", "published", "in_review", "needs_rework", "held", "edits_requested")
TITLE_SAME = 0.85
MAX_CANDIDATES = 12
JUDGE_TIMEOUT_S = float(os.environ.get("DEDUP_JUDGE_TIMEOUT_S", "300"))


def _names(text: str) -> set:
    words = re.findall(r"[A-Za-z][A-Za-z\-]+", (text or "").replace("'s", "").replace("’s", ""))
    return {w.lower() for w in words if len(w) >= 3 and w.lower() not in GENERIC}


def _norm_title(t: str) -> str:
    return " ".join(sorted(_names(t)))


def _shares(a: set, b: set) -> int:
    return sum(1 for x in a if any(x == y or SequenceMatcher(None, x, y).ratio() >= 0.85 for y in b))


def exempt(story: dict) -> bool:
    return bool(story.get("allow_duplicate") or story.get("teaser_of") or story.get("source_story_id")
                or story.get("status") in ("approved", "published"))


async def _summary(s: dict) -> str:
    parts = [s.get("title_english") or "", s.get("title_hindi") or ""]
    if s.get("autopilot_topic"):
        t = await db.autopilot_topics.find_one({"_id": s["autopilot_topic"]}, {"topic": 1})
        if t:
            parts.append(t.get("topic") or "")
    if len(" ".join(parts)) < 200:
        parts += [str(s.get(k) or "") for k in ("conflict", "climax", "resolution")]
        chunks = (s.get("script") or {}).get("chunks") or []
        parts += [str(c.get("voiceover") or "") for c in chunks[:4]]
    text = " ".join(p for p in parts if p).strip()
    if len(text) < 200:
        text += " " + str(s.get("source_text") or "")[:900]
    return re.sub(r"\s+", " ", text)[:1200]


def _series_key(s: dict) -> str:
    v = s.get("series")
    return str((v.get("key") or v.get("id") or "") if isinstance(v, dict) else (v or ""))


async def produced(channel_id: str, exclude: dict) -> list:
    q = {"channel_id": channel_id, "_id": {"$ne": exclude.get("_id")},
         "teaser_of": {"$exists": False}, "source_story_id": {"$in": ["", None]},
         "$or": [{"status": {"$in": ["approved", "published"]}},
                 {"status": {"$in": list(PRODUCED_STATUSES)}, "media.final": {"$exists": True, "$nin": ["", None]}}]}
    rows = [s async for s in db.stories.find(q, {"title_english": 1, "title_hindi": 1, "status": 1, "series": 1,
                                                 "autopilot_topic": 1, "conflict": 1, "climax": 1, "resolution": 1,
                                                 "source_text": 1, "script.chunks": {"$slice": 4}, "created_at": 1})]
    # the later of two made-but-unapproved copies is the repeat; an approved / published video always counts
    born = exclude.get("created_at")
    if born:
        rows = [r for r in rows if r.get("status") in ("approved", "published") or (r.get("created_at") and r["created_at"] < born)]
    series = _series_key(exclude)
    if series:
        rows = [r for r in rows if _series_key(r) != series]
    return rows


async def _judge(new_text: str, cands: list) -> dict:
    from services import director
    listing = "\n".join([f"- id {c['_id']}: {await _summary(c)}" for c in cands])
    prompt = (f"NEW story:\n{new_text}\n\nEARLIER videos already made:\n{listing}\n\n"
              "Is the NEW story the SAME episode as one of the EARLIER videos — the same main events retold, even under "
              "another title, from another character's point of view, or in another language? A DIFFERENT episode that "
              "only has the same characters is NOT the same. Return ONLY JSON: "
              "{\"same_as\": \"<the earlier id, or empty>\", \"reason\": \"<one sentence>\"}")
    return await director.ask(prompt, system="You compare Indian traditional stories precisely. JSON only.",
                              local_session="story-dedup", reasoning=True) or {}


async def find_duplicate(story: dict, text: str = "", judge: bool = True) -> dict | None:
    """The produced story this one repeats ({_id, title, reason, how}), or None. text: a topic before it is a story.
    judge=False (prepare / render checks): the title rule and the verdict saved at scripting only — the local judge
    model runs on the CPU and took over 15 min while busy (2026-11-28 dry run), too long to hold a render worker."""
    if exempt(story):
        return None
    rows = await produced(story.get("channel_id"), story)
    if not rows:
        return None
    title = story.get("title_english") or ""
    if title:
        nt = _norm_title(title)
        for r in rows:
            if nt and SequenceMatcher(None, nt, _norm_title(r.get("title_english") or "")).ratio() >= TITLE_SAME:
                return {"_id": r["_id"], "title": r.get("title_english") or r.get("title_hindi"),
                        "reason": "same title", "how": "title"}
    mine = _names(title) | (_names(text) if text else set())
    for c in story.get("characters") or []:
        if isinstance(c, dict):
            mine |= _names(c.get("name") or "")
    if not mine:
        return None
    scored = sorted(((_shares(mine, _names(r.get("title_english") or "")), r) for r in rows), key=lambda x: -x[0])
    cands = [r for n, r in scored if n > 0][:MAX_CANDIDATES]
    if not cands:
        return None
    against = sorted(c["_id"] for c in cands)
    cached = story.get("dedup") or {}
    if not text and cached.get("dup_of") and not judge:
        return {"_id": cached["dup_of"], "title": cached.get("dup_title"), "reason": cached.get("reason", ""), "how": "judge"}
    if not judge:
        return None
    if not text and cached.get("against") == against:
        hit = cached.get("dup_of")
        return {"_id": hit, "title": cached.get("dup_title"), "reason": cached.get("reason", ""), "how": "judge"} if hit else None
    try:
        # capped: the CPU judge gave no verdict in 50 min while the server was busy (2026-11-28 dry run) — a script job
        # must not wait on it; no answer in time = not blocked (the title rule still applies at every check)
        v = await asyncio.wait_for(_judge(text or await _summary(story), cands), JUDGE_TIMEOUT_S)
    except Exception as e:  # the judge unavailable never blocks a story; the next check asks again
        print(f"[dedup] judge unavailable ({type(e).__name__}: {str(e)[:120]})", flush=True)
        return None
    same = str(v.get("same_as") or "").strip()
    hit = next((c for c in cands if c["_id"] == same), None)
    out = {"_id": hit["_id"], "title": hit.get("title_english") or hit.get("title_hindi"),
           "reason": str(v.get("reason") or "")[:300], "how": "judge"} if hit else None
    if story.get("_id") and not text:
        await db.stories.update_one({"_id": story["_id"]}, {"$set": {"dedup": {
            "checked_at": utcnow(), "against": against, "dup_of": out["_id"] if out else "",
            "dup_title": out["title"] if out else "", "reason": out["reason"] if out else str(v.get("reason") or "")[:300]}}})
    return out


async def block_if_duplicate(story_id: str, where: str, judge: bool = True) -> dict | None:
    """Archive the story when it repeats a produced one; returns the duplicate (or None, and the story is untouched)."""
    s = await db.stories.find_one({"_id": story_id})
    if not s:
        return None
    dup = await find_duplicate(s, judge=judge)
    if not dup:
        return None
    await db.stories.update_one({"_id": story_id}, {"$set": {
        "status": "archived", "duplicate_of": dup["_id"], "error": "",
        "stage": f"Not made: the same story as the earlier video “{dup['title']}” ({dup['reason'][:160]}). "
                 "Set allow_duplicate to make it anyway."}})
    print(f"[dedup] {story_id} archived {where}: same story as {dup['_id']} ({dup['how']}: {dup['reason'][:120]})", flush=True)
    try:
        import health
        health.telegram(f"♻️ Not made again: {s.get('title_hindi') or s.get('title_english') or story_id}\n"
                        f"It is the same story as the earlier video “{dup['title']}”. Archived {where}.")
    except Exception:
        pass
    return dup
