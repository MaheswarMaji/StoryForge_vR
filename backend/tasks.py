import asyncio
import json
import os

from db import db
from models import Book, Story, utcnow
from services import agents, ocr
from services.limits import MAX_SCENES, MAX_SECONDS


async def run_ocr_job(job, setp):
    book_id = job["ref_id"]
    # new OCR text → story detection starts again from the first page (stories already saved are still not duplicated)
    await db.books.update_one({"_id": book_id}, {"$set": {"status": "ocr_running", "progress": 2, "error": "",
                                                          "segment": {}}})
    total, langs = await ocr.run_ocr(book_id, setp)
    await db.books.update_one({"_id": book_id}, {"$set": {"status": "segmenting", "progress": 100}})
    from job_queue import enqueue
    await enqueue("segment", book_id, f"Segment stories: {book_id}")


# Story detection reads the whole book in page windows (was: only the first 22,000 characters ≈ 6 pages, so a
# 977-page Bhagwat Puran was searched on its opening pages alone). Each window is one identify_stories call
# (its prompt still holds at most 22,000 characters); one page of overlap lets a story that crosses a window
# edge be seen whole in one of them, and the duplicate is dropped.
SEGMENT_WINDOW_CHARS = int(os.environ.get("SEGMENT_WINDOW_CHARS", "20000"))
SEGMENT_MAX_STORIES = int(os.environ.get("SEGMENT_MAX_STORIES", "500"))
# scripts are queued automatically for the first N stories of a book, as before (it kept ≤12); the rest stay
# drafts for the owner to pick — a whole Puran can hold hundreds, and each script is a long LLM job
SEGMENT_AUTO_SCRIPT = int(os.environ.get("SEGMENT_AUTO_SCRIPT", "12"))


def _segment_windows(pages, limit=SEGMENT_WINDOW_CHARS):
    """[(text, first_page, last_page)] — consecutive pages up to `limit` characters, each window starting
    with the previous window's last page. A single page longer than the limit is cut to it."""
    blocks = [(p["page"], f"[Page {p['page']}]\n{p['text']}"[:limit]) for p in pages if (p.get("text") or "").strip()]
    windows, i = [], 0
    while i < len(blocks):
        j, size = i, 0
        while j < len(blocks) and (j == i or size + len(blocks[j][1]) + 2 <= limit):
            size += len(blocks[j][1]) + 2
            j += 1
        windows.append(("\n\n".join(b for _, b in blocks[i:j]), blocks[i][0], blocks[j - 1][0]))
        if j >= len(blocks):
            break
        i = j - 1 if j - 1 > i else j  # overlap one page, but always move forward
    return windows


def _norm_title(s) -> str:
    import re
    return re.sub(r"[\W_]+", "", str(s or "").lower())


def _same_story(a: dict, b: dict) -> bool:
    """Same title (Hindi or English), or the same span of pages (≥60% of the shorter one overlaps)."""
    for k in ("title_hindi", "title_english"):
        ta, tb = _norm_title(a.get(k)), _norm_title(b.get(k))
        if ta and ta == tb:
            return True
    try:
        a0, a1, b0, b1 = (int(a.get("page_start") or 0), int(a.get("page_end") or 0),
                          int(b.get("page_start") or 0), int(b.get("page_end") or 0))
    except (TypeError, ValueError):
        return False
    if not (a0 and b0):
        return False
    a1, b1 = max(a0, a1), max(b0, b1)
    overlap = min(a1, b1) - max(a0, b0) + 1
    return overlap > 0 and overlap >= 0.6 * min(a1 - a0 + 1, b1 - b0 + 1)


def _story_pages(s: dict, p0: int, p1: int) -> tuple:
    """The story's pages as the model gave them, kept inside the part it read (it sees only pages p0..p1)."""
    def _int(v):
        try:
            return int(v or 0)
        except (TypeError, ValueError):
            return 0
    first, last = _int(s.get("page_start")), _int(s.get("page_end"))
    if not p0 <= first <= p1:
        first = p0
    if not first <= last <= p1:
        last = max(first, min(p1, last)) if last else first
    return first, last


def _story_quotes(book_source, pages, key_lines, first: int, last: int, src_text: str) -> list:
    """Up to 3 authentic lines, copied verbatim from the OCR text: the verses the model pointed at (page + ॥ n ॥),
    else the story's first spoken lines. The first one is the hook."""
    out, seen = [], set()
    for k in (key_lines if isinstance(key_lines, list) else [])[:5]:
        if not isinstance(k, dict):
            continue
        try:
            pg, vs = int(k.get("page") or 0), int(k.get("verse") or 0)
        except (TypeError, ValueError):
            continue
        if not (first - 1 <= pg <= last + 1) or vs <= 0:
            continue
        line = book_source.verse_line(pages, pg, vs)
        if line and line not in seen:
            seen.add(line)
            out.append({"text": line, "page": pg, "verse": vs, "from": "model"})
    if len(out) < 2:  # a verse whose ॥ n ॥ OCR lost cannot be located: top up with the story's own spoken lines
        out += [{"text": t, "from": "dialogue"} for t in book_source.dialogue_lines(src_text) if t not in seen]
    for i, q in enumerate(out[:3]):
        q["kind"] = "hook" if i == 0 and q["from"] == "model" else "line"
    return out[:3]


async def run_segment_job(job, setp):
    book_id = job["ref_id"]
    book = await db.books.find_one({"_id": book_id})
    if not book or not book.get("pages"):
        raise RuntimeError("book has no OCR text")

    windows = _segment_windows(book["pages"])
    if not windows:
        raise RuntimeError("book has no OCR text")
    # resumable: an API restart re-queues a running job from the start; windows already read are skipped and
    # stories already saved for this book are never inserted twice
    seg = book.get("segment") or {}
    if seg.get("windows") != len(windows):
        seg = {"windows": len(windows), "done": 0, "failed": []}
    done = int(seg.get("done") or 0)
    channel = await db.channels.find_one({"_id": book["channel_id"]})
    known = [s async for s in db.stories.find({"book_id": book_id},
                                               {"title_hindi": 1, "title_english": 1, "page_start": 1, "page_end": 1})]
    print(f"[segment] {book_id}: {len(windows)} windows, resuming at {done}, {len(known)} stories already saved", flush=True)
    # where every page sits in the book (स्कन्ध / अध्याय / verses), read from the OCR headings — deterministic
    from services import book_source
    pages = book["pages"]
    structure = book_source.book_structure(pages)
    granth_votes = dict(seg.get("granth_votes") or {})

    def _granth(own: str) -> str:
        if own:
            granth_votes[own] = granth_votes.get(own, 0) + 1
        return max(granth_votes, key=granth_votes.get) if granth_votes else ""

    def _plan():  # every part not yet read, then one more try at each part that failed (this run or before)
        for w in range(done, len(windows)):
            yield w, False
        for w in list(seg.get("failed") or []):
            yield w, True

    n = 0
    for w, retry in _plan():
        if len(known) >= SEGMENT_MAX_STORIES:
            print(f"[segment] {book_id}: stopped at the {SEGMENT_MAX_STORIES}-story limit (window {w + 1})", flush=True)
            break
        text, p0, p1 = windows[w]
        stage = f"Reading pages {p0}–{p1} (part {w + 1}/{len(windows)}, {len(known)} stories so far)"
        await setp(5 + int(w / len(windows) * 90), stage)

        async def _beat():  # one call can wait a long time on the shared CPU Ollama; keep the job visibly alive
            while True:
                await asyncio.sleep(300)
                await setp(None, stage)
        beat = asyncio.create_task(_beat())
        try:
            stories, cost = await agents.identify_stories(
                book.get("filename", ""), text, (channel or {}).get("name", "Story channel"),
                context=book_source.window_context(structure, p0, p1))
        except Exception as e:
            # one unreadable part must not lose the rest of the book
            print(f"[segment] {book_id} pages {p0}–{p1}: {str(e)[:300]}", flush=True)
            seg["failed"] = sorted(set(seg.get("failed") or []) | {w})
            stories, cost = [], 0.0
        else:
            seg["failed"] = [f for f in (seg.get("failed") or []) if f != w]
        finally:
            beat.cancel()
        for s in stories:
            if len(known) >= SEGMENT_MAX_STORIES:
                break
            if not isinstance(s, dict) or not (s.get("title_hindi") or s.get("title_english")):
                continue
            if any(_same_story(s, k) for k in known):
                continue
            first, last = _story_pages(s, p0, p1)
            ref = book_source.source_ref(structure, _granth(str(s.get("granth") or "").strip()[:80]), first, last)
            src_text = book_source.story_text(pages, first, last + 1)
            story = Story(
                book_id=book_id, channel_id=book["channel_id"], owner_id=book.get("owner_id") or "",
                title_hindi=str(s.get("title_hindi", "")).strip(),
                title_english=str(s.get("title_english", "")).strip(),
                source=book_source.source_label(ref) or str(s.get("source", "")),
                source_ref={**ref, "model_source": str(s.get("source", ""))[:200]},
                source_quotes=_story_quotes(book_source, pages, s.get("key_lines"), first, last, src_text),
                source_text=src_text,
                page_start=first, page_end=last,
                category=str(s.get("category", "Folk")),
                characters=s.get("characters") if isinstance(s.get("characters"), list) else [],
                setting=str(s.get("setting", "")), conflict=str(s.get("conflict", "")),
                twist=str(s.get("twist", "")), climax=str(s.get("climax", "")),
                resolution=str(s.get("resolution", "")), moral=str(s.get("moral", "")),
                emotional_tone=str(s.get("emotional_tone", "")),
                target_audience=str(s.get("target_audience", "General")),
                visual_style=str(s.get("visual_style", "")),
                estimated_length=str(s.get("estimated_length", "90s")),
                cost={"llm": round(cost / max(len(stories), 1), 5), "tts": 0.0, "image": 0.0,
                      "total": round(cost / max(len(stories), 1), 5)},
            )
            await db.stories.insert_one(story.to_mongo())
            known.append(story.to_mongo())
            n += 1
            # queue the first stories' scripts as they are found — a whole book takes many hours to read
            if int(seg.get("auto_scripted") or 0) < SEGMENT_AUTO_SCRIPT:
                from job_queue import enqueue
                await enqueue("script", story.id, f"Script: {story.title_english[:40]}")
                seg["auto_scripted"] = int(seg.get("auto_scripted") or 0) + 1
        if not retry:
            seg["done"] = w + 1
        seg["granth_votes"] = granth_votes
        await db.books.update_one({"_id": book_id}, {"$set": {"segment": seg}})

    failed = seg.get("failed") or []
    if failed and len(failed) == len(windows):
        await db.books.update_one({"_id": book_id}, {"$set": {"segment": {}}})  # a retry reads the book again
        raise RuntimeError(f"story detection failed on every part of the book ({len(windows)} parts) — see api.log")
    print(f"[segment] {book_id}: {n} new stories, {len(known)} in all; parts failed: {failed}", flush=True)
    # one name for the whole book: stories found before the name was clear get the book's majority granth
    if granth_votes:
        top = max(granth_votes, key=granth_votes.get)
        async for st in db.stories.find({"book_id": book_id}, {"source_ref": 1}):
            ref = dict(st.get("source_ref") or {})
            if ref and ref.get("granth") != top:
                ref["granth"] = top
                await db.stories.update_one({"_id": st["_id"]}, {"$set": {
                    "source_ref": ref, "source": book_source.source_label(ref)}})
    await db.books.update_one({"_id": book_id}, {"$set": {"status": "segmented", "progress": 100}})


# ──────────────────────────────────────────────────────────────────────────────
# Script pipeline helpers
#
# The pipeline generates the script in two phases:
#   Phase 1 (agents.plan_cast)     — decide the character roster.
#   Phase 2 (agents.write_script)  — write the scenes with the roster pinned.
# After Phase 2 the cast IDs are verified against the roster; unknown IDs trigger
# one retry with the offending names rejected. _reconcile_cast is kept as a
# defence-in-depth fallback for the case where the retry still drifts.
# ──────────────────────────────────────────────────────────────────────────────

def _as_sheet_dict(sheet) -> dict:
    """Normalize a character_sheet that may be a dict or a plain string."""
    if isinstance(sheet, dict):
        return sheet
    if isinstance(sheet, str) and sheet.strip():
        return {"anchor": sheet.strip()}
    return {}


def _find_empty_visuals(script: dict) -> list:
    """Indices of chunks where both 'visual' and 'video_prompt' are empty.
    studio_local.build_request rejects those; catching them here avoids a
    5-minute render that dies at image time."""
    bad = []
    for i, ch in enumerate(script.get("chunks") or []):
        if not isinstance(ch, dict):
            continue
        v = (ch.get("visual") or "").strip()
        vp = (ch.get("video_prompt") or "").strip()
        if not v and not vp:
            bad.append(i)
    return bad


async def _fix_cast_metadata(script: dict, characters: list, prefer_model: str = "") -> int:
    """Re-derive chunk cast arrays from their visual prompts with one batched
    LLM call. Returns the number of chunks whose cast was updated.

    Rationale: write_script frequently emits cast arrays that disagree with the
    visual text (e.g. cast=['boy'] for a scene described as "the boy beside his
    father"). Downstream this causes QA to flag character-consistency, and
    regenerating such a segment uses the wrong reference image. A single
    deterministic prompt with the full roster + all visuals fixes it in ~10s.
    """
    chunks = script.get("chunks") or []
    if not chunks or not characters:
        return 0
    from services.llm import ask_json_fast

    roster_brief = [
        {"id": c["id"], "name": c.get("name", ""),
         "description": (c.get("description") or "")[:160]}
        for c in characters
        if isinstance(c, dict) and c.get("id")
    ]
    scenes = [
        {"i": i,
         "visual": (ch.get("visual") or "")[:400],
         "video_prompt": (ch.get("video_prompt") or "")[:400],
         "current_cast": ch.get("cast") or []}
        for i, ch in enumerate(chunks) if isinstance(ch, dict)
    ]

    prompt = (
        "You are fixing the cast metadata of a video script. For each scene, "
        "the 'visual' and 'video_prompt' text describes what happens on screen. "
        "Return the correct list of character IDs physically visible in that "
        "scene.\n\n"
        f"CHARACTER ROSTER:\n{json.dumps(roster_brief, ensure_ascii=False, indent=2)}\n\n"
        f"SCENES:\n{json.dumps(scenes, ensure_ascii=False, indent=2)}\n\n"
        "Rules:\n"
        "- Use ONLY ids from the roster above.\n"
        "- Include a character if their name OR role is mentioned in the visual. "
        "For example, 'his father' means include the character whose role is the "
        "father; 'the ferryman' means include the character named 'Suresh, the "
        "ferryman'; 'Anand' means include the character named Anand.\n"
        "- Include a character if their physical description clearly appears "
        "(clothing, hair, distinctive features).\n"
        "- Return [] only for genuinely environment-only scenes.\n"
        "- If the current_cast already looks correct, keep it.\n"
        "- Every scene index must appear in your output.\n\n"
        'Return ONLY JSON: {"casts": {"<i>": ["id", ...]}}'
    )
    try:
        data = await ask_json_fast(
            "You fix cast metadata. Return ONLY JSON.",
            prompt, session="cast-metadata-fix", model=prefer_model)
    except Exception as e:
        print(f"[script] cast metadata fix skipped ({str(e)[:140]})", flush=True)
        return 0

    casts = data.get("casts") if isinstance(data.get("casts"), dict) else {}
    known = {c["id"].lower() for c in characters
             if isinstance(c, dict) and isinstance(c.get("id"), str)}
    changed = 0
    for idx_str, new_cast in casts.items():
        try:
            idx = int(idx_str)
        except (TypeError, ValueError):
            continue
        if idx < 0 or idx >= len(chunks):
            continue
        if not isinstance(new_cast, list):
            continue
        clean, seen = [], set()
        for cid in new_cast:
            if not isinstance(cid, str):
                continue
            low = cid.lower()
            if low in known and low not in seen:
                seen.add(low); clean.append(cid)
        if clean and clean != chunks[idx].get("cast"):
            chunks[idx]["cast"] = clean
            changed += 1
    if changed:
        print(f"[script] cast metadata fix: updated {changed}/{len(chunks)} "
              f"scene(s)", flush=True)
    return changed


def _script_quality_issues(script: dict, target_seconds: int) -> dict:
    """Deterministic content-quality problems in a script. Empty dict = pass.

    JSON Schema enforces shape (a chunk has a voiceover string, a cast array,
    etc.) but cannot enforce meaning. The LLM has produced schema-valid scripts
    where every voiceover was the same line, or where the chunk count was
    12 for a 9-chunk target. This catches those before they reach render.

    Keys returned:
      duplicate_voiceovers  — list of (first_idx, dup_idx, text_snippet)
      chunk_count_out_of_range — tuple (actual, lo, hi)
      missing_beats         — list of required beats not present
    """
    chunks = script.get("chunks") or []
    issues = {}

    seen, dups = {}, []
    for i, ch in enumerate(chunks):
        if not isinstance(ch, dict):
            continue
        text = " ".join((ch.get("voiceover") or "").split())
        if not text:
            continue
        key = text.lower()
        near = next((j for k, j in seen.items() if __import__("difflib").SequenceMatcher(None, k, key).ratio() > 0.8), None)
        if key in seen or near is not None:
            dups.append((seen.get(key, near), i, text[:80]))
        else:
            seen[key] = i
    if dups:
        issues["duplicate_voiceovers"] = dups

    expected = max(3, round(max(30, min(MAX_SECONDS, int(target_seconds or 90))) / 10))
    lo, hi = int(expected * 0.85), int(expected * 1.15)
    # Smart Shot pieces of one scene share a "group": count scenes, not shots
    n_scenes = len({("g", ch.get("group")) if isinstance(ch, dict) and ch.get("group") is not None else ("i", k)
                    for k, ch in enumerate(chunks)})
    if not (lo <= n_scenes <= hi):
        issues["chunk_count_out_of_range"] = (n_scenes, lo, hi)

    present = {c.get("beat") for c in chunks if isinstance(c, dict)}
    required = {"hook", "story", "twist", "climax", "action", "lesson"}
    missing = sorted(required - present)
    if missing:
        issues["missing_beats"] = missing

    # E2E Dhundhumar v2 2026-10-20: every video_prompt was the same "X standing in front of a desert" portrait, so the
    # stills repeated one pose and the demon/battle never appeared
    import difflib
    vps = [str(ch.get("video_prompt") or ch.get("visual") or "").lower() for ch in chunks if isinstance(ch, dict)]
    similar = sum(difflib.SequenceMatcher(None, a, b).ratio() > 0.75 for a, b in zip(vps, vps[1:]))
    if len(vps) > 2 and similar >= max(2, (len(vps) - 1) // 2):
        issues["repetitive_visuals"] = similar

    # no caste slurs / derogatory community terms in narration or captions (owner channel safety, 2026-10-21)
    from services.autopilot import SLURS
    bad = [k for k, ch in enumerate(chunks) if isinstance(ch, dict) and SLURS.search(str(ch.get("voiceover") or ""))]
    if bad:
        issues["offensive_terms"] = bad

    # E2E Dhundhumar 2026-10-20: 4 of 10 chunks were lesson/CTA — the story itself got 6 scenes
    lessons = sum(1 for ch in chunks if isinstance(ch, dict) and (ch.get("beat") or "").lower() == "lesson")
    if lessons > 2:   # owner 2026-10-21: one to two lessons per video
        issues["too_many_lessons"] = lessons
    elif lessons == 0 and len(chunks) >= 3:
        issues["no_lesson"] = True

    # Preaching padding (2026-10-23): Muchukunda ended with 8 and Garuda with 10 moralising lines in a row, labelled
    # "story"/"action" so the lesson count missed them — a minute of sermon where viewers leave. Allowed: the lesson
    # line(s), the call to follow, and one reflective line.
    # spoken length (2026-10-23): a 5-min Muchukunda script had 287 words ≈ 120 s of narration; scene counts alone let it
    # through and the duration gate would only have failed it after ~8 h of rendering. ~2.4 Hindi words/s (Edge Madhur).
    words = sum(len(str(ch.get("voiceover") or "").split()) for ch in chunks if isinstance(ch, dict))
    est = words / 2.4
    if target_seconds and target_seconds >= 60 and est < 0.8 * target_seconds:
        issues["narration_too_short"] = (round(est), int(target_seconds), words)

    # sentence fragments: a shot cut mid-sentence ("इंद्र के वरदान के अनुसार,") — Muchukunda 2026-10-23
    frags = [i for i, ch in enumerate(chunks) if isinstance(ch, dict) and str(ch.get("voiceover") or "").strip()
             and (str(ch.get("voiceover")).strip()[-1] in ",;:—-" or len(str(ch.get("voiceover")).split()) < 4)]
    if frags:
        issues["fragments"] = frags
    preach = [i for i, ch in enumerate(chunks) if isinstance(ch, dict) and SERMON.search(str(ch.get("voiceover") or ""))]
    if len(preach) > 3:
        issues["sermon_padding"] = preach
    # narration that talks ABOUT the video instead of telling the story is read aloud as is ("स्क्रीन काला पड़ गया",
    # "कथाकार ने कहा", Latin "Hanuman" inside a Hindi line — staged local script 2026-10-24)
    meta = [i for i, ch in enumerate(chunks) if isinstance(ch, dict) and (
        META.search(str(ch.get("voiceover") or ""))
        or (_re.search(r"[\u0900-\u097F]", str(ch.get("voiceover") or ""))
            and _re.search(r"\b[A-Za-z]{3,}\b", str(ch.get("voiceover") or ""))))]
    if meta:
        issues["meta_narration"] = meta

    return issues


import re as _re
META = _re.compile(r"(स्क्रीन|कैमरा|फ्रेम|दृश्य रूप से|कथाकार|नैरेटर|दर्शकों को|वीडियो में|इस वीडियो|"
                   r"screen|camera|narrator|viewers|this video)", _re.I)
SERMON = _re.compile(r"(सिखा(ती|ता|ते)|सीख|शिक्षा|संदेश|याद (रखें|दिलाती|दिलाता|करें)|हमें .{0,60}(चाहिए|सिखाती)|"
                     r"कथा का सार|कहानी का सार|सच्चा .{0,25}(वही|है)|सच्ची .{0,25}(वही|है)|कमेंट|फॉलो|सब्सक्राइब|"
                     r"हम सब|हमारे जीवन|अपने जीवन|teaches us|lesson|moral of|subscribe|follow us)", _re.I)


def _find_unknown_casts(script: dict, roster: list) -> set:
    """Cast IDs referenced in chunks that are not in the roster (case-insensitive)."""
    known = {c["id"].lower() for c in roster
             if isinstance(c, dict) and isinstance(c.get("id"), str) and c["id"].strip()}
    out = set()
    for ch in (script.get("chunks") or []):
        if not isinstance(ch, dict):
            continue
        cast = ch.get("cast")
        if not isinstance(cast, list):
            continue
        for cid in cast:
            if isinstance(cid, str) and cid.strip() and cid.lower() not in known:
                out.add(cid)
    return out


async def _reconcile_cast(script: dict, characters: list) -> tuple:
    """Defence-in-depth fallback: an LLM pass that maps unknown cast IDs to
    existing characters or adds new ones. Called after Phase 2's own retry;
    ideally never fires. If it does fire, it appends new character descriptions
    so the caller can extend the continuity anchor.

    Mutates script["chunks"] in place. Returns
    (characters, script, added_anchor_descriptions)."""
    from services.llm import ask_json_fast

    chunks = script.get("chunks")
    if not isinstance(chunks, list) or not chunks:
        return characters, script, []

    known = {c["id"].lower() for c in characters
             if isinstance(c, dict) and isinstance(c.get("id"), str) and c["id"].strip()}

    unknown = {}
    for i, ch in enumerate(chunks):
        if not isinstance(ch, dict):
            continue
        cast = ch.get("cast")
        if not isinstance(cast, list):
            continue
        for cid in cast:
            if not isinstance(cid, str) or not cid.strip():
                continue
            if cid.lower() in known:
                continue
            excerpt = (ch.get("visual") or ch.get("video_prompt") or ch.get("voiceover") or "")[:200]
            unknown.setdefault(cid, []).append(
                f"  scene {i} ({ch.get('beat', '?')}): {excerpt}")

    if not unknown:
        return characters, script, []

    print(f"[script] reconciling {len(unknown)} unknown cast id(s): {sorted(unknown)}",
          flush=True)

    seeded_str = "\n".join(
        f"  {c['id']} | {c.get('name', '')} | {(c.get('description') or '')[:140]}"
        for c in characters
    ) or "  (none — this story has no seeded characters)"

    unknown_str = "\n".join(
        f"'{cid}':\n" + "\n".join(excerpts[:4])
        for cid, excerpts in unknown.items()
    )

    prompt = f"""A story script uses cast IDs that are not in the character roster.

SEEDED CHARACTERS (id | name | description):
{seeded_str}

UNKNOWN IDs AND WHERE THEY APPEAR:
{unknown_str}

For each unknown ID, choose ONE action:
- "map" — it is clearly an alias for a seeded character: same person, same role,
  described identically in the scene text. Provide the closest seeded id.
- "add" — it is a genuinely new character. Write a dense VISUAL description.

Prefer "add" when in doubt. A wrong merge silently corrupts two characters for
the whole render; an extra character entry is harmless.

Return ONLY valid JSON:
{{
  "map": {{"<unknown_id>": "<seeded_id>"}},
  "add": [
    {{"id": "<unknown_id>", "name": "<display name>",
      "description": "<dense VISUAL description>"}}
  ]
}}"""

    try:
        data = await ask_json_fast(
            "You reconcile a story's cast list. Return ONLY JSON.",
            prompt, session="cast-reconcile")
    except Exception as e:
        print(f"[script] cast reconcile LLM unavailable ({str(e)[:140]}) — "
              f"dropping unknown cast ids", flush=True)
        for ch in chunks:
            if isinstance(ch, dict) and isinstance(ch.get("cast"), list):
                ch["cast"] = [c for c in ch["cast"]
                              if isinstance(c, str) and c.lower() in known]
        script["chunks"] = chunks
        return characters, script, []

    id_map = data.get("map") if isinstance(data.get("map"), dict) else {}
    new_chars = data.get("add") if isinstance(data.get("add"), list) else []

    renamed = 0
    for ch in chunks:
        if not isinstance(ch, dict) or not isinstance(ch.get("cast"), list):
            continue
        new_cast = []
        for cid in ch["cast"]:
            if not isinstance(cid, str):
                continue
            mapped = id_map.get(cid, cid)
            if mapped != cid:
                renamed += 1
            new_cast.append(mapped)
        seen, deduped = set(), []
        for cid in new_cast:
            key = cid.lower()
            if key not in seen:
                seen.add(key)
                deduped.append(cid)
        ch["cast"] = deduped

    added, added_anchor_descriptions = 0, []
    for c in new_chars:
        if not isinstance(c, dict):
            continue
        cid = (c.get("id") or "").strip()
        name = (c.get("name") or "").strip()
        desc = (c.get("description") or "").strip()
        if not cid or not name or not desc or cid.lower() in known:
            continue
        characters.append({"id": cid, "name": name, "description": desc})
        known.add(cid.lower())
        added += 1
        added_anchor_descriptions.append(f"{name}: {desc}")

    still_unknown = set()
    for ch in chunks:
        if isinstance(ch, dict) and isinstance(ch.get("cast"), list):
            for cid in ch["cast"]:
                if isinstance(cid, str) and cid.lower() not in known:
                    still_unknown.add(cid)
    if still_unknown:
        print(f"[script] dropping unresolvable cast ids after reconcile: "
              f"{sorted(still_unknown)}", flush=True)
        for ch in chunks:
            if isinstance(ch, dict) and isinstance(ch.get("cast"), list):
                ch["cast"] = [c for c in ch["cast"]
                              if isinstance(c, str) and c.lower() in known]

    script["chunks"] = chunks
    print(f"[script] cast reconciliation: renamed={renamed}, added={added}", flush=True)
    return characters, script, added_anchor_descriptions


def _fallback_script(story):
    """Deterministic script built from the story's own fields, used when
    script generation fails outright. Produces a valid chunk list so produce
    can still run."""
    chars = story.get("characters") or []
    def _line(k, d=""):
        v = (story.get(k) or "").strip() or d
        return v[:280]
    return {
        "chunks": [
            {"beat": "hook", "voiceover": _line("conflict", _line("setting")),
             "visual": story.get("setting", ""), "cast": [],
             "camera": "zoom_in", "emotion": "storytelling",
             "music_mood": "devotional", "video_prompt": story.get("setting", "")},
            {"beat": "story", "voiceover": _line("climax", _line("conflict")),
             "visual": story.get("setting", ""), "cast": [],
             "camera": "zoom_in", "emotion": "storytelling",
             "music_mood": "suspense", "video_prompt": story.get("setting", "")},
            {"beat": "lesson", "voiceover": _line("moral", _line("resolution")),
             "visual": story.get("setting", ""), "cast": [],
             "camera": "static", "emotion": "storytelling",
             "music_mood": "moral", "video_prompt": story.get("setting", "")},
        ],
        "character_sheet": {"anchor": "; ".join(
            f"{c.get('name')}: {c.get('description')}" for c in chars
            if isinstance(c, dict) and c.get("name") and c.get("description"))},
        "characters": chars,
        "voice": {"language": "hi", "tone": "Warm storytelling"},
        "music": {"instruments": ["sitar", "tabla"]},
        "cta_text": "Follow for more stories",
        "_fallback": True,
    }


def _apply_multishot(story: dict, script: dict, characters: list):
    """Smart Shot (render option multishot = key | all): split long key scenes into 2-3 framed shots before saving."""
    from services import multishot
    mode = (story.get("render") or {}).get("multishot") or "off"
    if mode == "off" or not script.get("chunks"):
        return
    new, mapping = multishot.expand(script["chunks"], characters, mode)
    multishot.rejoin_fragments(new)  # belt and braces: no shot may end mid-sentence
    if len(new) > MAX_SCENES:  # never drop narration to fit
        print(f"[script] multi-shot skipped: {len(new)} shots exceed 24", flush=True)
    elif len(new) != len(script["chunks"]):
        print(f"[script] multi-shot: {len(script['chunks'])} scenes -> {len(new)} shots", flush=True)
        script["chunks"] = new
    # a shot cut from one scene can equal the next scene's line (writer repeated it): narrate each line once
    seen, kept = set(), []
    for ch in script.get("chunks") or []:
        key = " ".join(str(ch.get("voiceover") or "").split()).strip(" ,।.").lower()
        import difflib
        if key and (key in seen or any(difflib.SequenceMatcher(None, k, key).ratio() > 0.85 for k in seen)):
            continue
        seen.add(key)
        kept.append(ch)
    if len(kept) != len(script.get("chunks") or []):
        print(f"[script] dropped {len(script['chunks']) - len(kept)} repeated narration line(s) after multi-shot", flush=True)
        script["chunks"] = kept


async def _apply_character_library(story_id: str):
    """Pin library characters (bible text + portrait as the studio reference) on a freshly written script."""
    try:
        from services import character_library
        matched = await character_library.apply_to_story(story_id)
        if matched:
            print(f"[script] character library applied: {matched}", flush=True)
    except Exception as e:
        print(f"[script] character library apply failed: {str(e)[:140]}", flush=True)


async def _make_titles(script: dict) -> dict:
    """A script without a title (2026-10-22: autopilot videos showed up untitled): ask for one, else use the hook."""
    chunks = script.get("chunks") or []
    lines = " ".join(str(c.get("voiceover") or "") for c in chunks[:4])[:900]
    try:
        from services import director
        out = await director.ask("Give a short, catchy title for this mythology video, in Hindi (Devanagari) and English. "
                                 f"Opening narration: {lines}\nReturn ONLY JSON: {{\"title_hindi\": \"\", \"title_english\": \"\"}}")
        t = {k: str(out.get(k) or "").strip()[:120] for k in ("title_hindi", "title_english") if str(out.get(k) or "").strip()}
        if t:
            return t
    except Exception:
        pass
    hook = " ".join(str((chunks[0] if chunks else {}).get("voiceover") or "").split()[:8]).strip(" ?।,")
    return {"title_hindi": hook} if hook else {}


class ScriptDeferred(Exception):
    """The strong model is unavailable: wait and retry instead of writing a degraded script."""


class ScriptRejected(Exception):
    """The script failed the blocking quality gates after its corrective rewrite."""


def _must_not_degrade(story: dict, e: Exception) -> bool:
    from services import director
    if isinstance(e, (NameError, TypeError, AttributeError, KeyError, SyntaxError, ImportError)):
        raise e  # a code bug must fail the job loudly (health alert), not burn the deferral budget (2026-10-22)
    return isinstance(e, director.CloudUnavailable) or bool(story.get("autopilot")) or int(story.get("target_seconds") or 90) >= 150


async def run_script_job(job, setp):
    """Wrapper: a deferred script waits (the story returns to draft; autopilot retries), a rejected one is never
    rendered — both are reported, neither falls back to a weaker script."""
    story_id = job["ref_id"]
    from services import story_dedup
    if await story_dedup.block_if_duplicate(story_id, "before scripting"):
        return  # the same story was already made (owner 2026-11-28) — archived, never scripted again
    try:
        await _run_script_job(job, setp)
        await db.stories.update_one({"_id": story_id}, {"$unset": {"planned_cast": ""}})
    except ScriptDeferred as e:
        n = int(((await db.stories.find_one({"_id": story_id}, {"script_deferrals": 1})) or {}).get("script_deferrals") or 0) + 1
        await db.stories.update_one({"_id": story_id}, {"$set": {
            "status": "draft", "stage": f"Waiting for the script model — retried automatically ({str(e)[:120]})",
            "script_deferred_at": utcnow(), "script_deferrals": n}})
        print(f"[script] deferred {story_id} (#{n}): {e}", flush=True)
    except ScriptRejected as e:
        await db.stories.update_one({"_id": story_id}, {"$set": {
            "status": "script_failed", "stage": f"Script rejected by the quality gates: {str(e)[:300]}"},
            "$unset": {"planned_cast": ""}})  # a re-script plans its cast afresh (the gate may have named a missing one)
        print(f"[script] REJECTED {story_id}: {e}", flush=True)
        try:
            import health
            s = await db.stories.find_one({"_id": story_id}, {"title_english": 1, "title_hindi": 1, "autopilot": 1})
            health.telegram(f"🚫 StoryForge script rejected (not rendered): {s.get('title_hindi') or s.get('title_english') or story_id}\n{str(e)[:400]}"
                            + ("\nAutopilot will re-script it once, then drop the topic." if s.get("autopilot") else ""))
        except Exception:
            pass


async def _run_script_job(job, setp):
    story_id = job["ref_id"]
    story = await db.stories.find_one({"_id": story_id})
    if not story:
        raise RuntimeError("story not found")
    channel = await db.channels.find_one({"_id": story["channel_id"]})

    await db.stories.update_one(
        {"_id": story_id},
        {"$set": {"status": "scripting", "stage": "Writing script", "error": ""}},
    )

    cost = 0.0

    # ── Phase 1: plan the character roster ───────────────────────────────────
    await setp(10, "Planning character roster")
    try:
        # a deferred script keeps its planned cast (story.planned_cast): plan-cast was 60-90 of the ~105 daily Gemini
        # requests 2026-11-28..12-02, re-planned by every retry of the same deferred topics
        kept = story.get("planned_cast") or []
        if kept and int(story.get("script_deferrals") or 0) > 0:
            roster, plan_cost = kept, 0.0
            print(f"[script] reusing the planned cast of {story_id} ({len(roster)} characters)", flush=True)
        else:
            roster, plan_cost = await agents.plan_cast(story, channel or {})
            await db.stories.update_one({"_id": story_id}, {"$set": {"planned_cast": roster}})
        cost += plan_cost
    except Exception as e:
        if _must_not_degrade(story, e):
            raise ScriptDeferred(f"cast planning: {str(e)[:160]}")
        print(f"[script] cast planning failed ({str(e)[:140]}) — "
              f"using the seeded roster only", flush=True)
        roster = [c for c in (story.get("characters") or [])
                  if isinstance(c, dict) and c.get("name") and c.get("description")]

    # character library (roadmap #1): library bible text replaces the planner's for known characters
    try:
        from services import character_library
        lib = await character_library.match_story({"owner_id": story.get("owner_id"), "characters": roster})
        if lib["matched"]:
            roster = lib["characters"]
            print(f"[script] character library: {lib['matched']}", flush=True)
    except Exception as e:
        print(f"[script] character library match failed: {str(e)[:140]}", flush=True)

    print(f"[script] roster planned: {[c['id'] for c in roster]}", flush=True)

    # ── Phase 2: write the script with the roster pinned ────────────────────
    await setp(20, "Writing retention script")
    try:
        script, write_cost = await agents.write_script(
            story, channel or {}, int(story.get("target_seconds") or 90),
            roster=roster)
        cost += write_cost
    except Exception as e:
        if _must_not_degrade(story, e):
            raise ScriptDeferred(f"script writing: {str(e)[:160]}")
        print(f"[script] LLM write failed ({str(e)[:140]}) — "
              f"building a minimal script from story fields", flush=True)
        script = _fallback_script(story)

    # ── Verification: unknown cast IDs → one retry with the offenders named ──
    unknown = _find_unknown_casts(script, roster)
    if unknown:
        print(f"[script] Phase 2 emitted unknown cast IDs: {sorted(unknown)} — "
              f"retrying once with these rejected", flush=True)
        try:
            retry_script, retry_cost = await agents.write_script(
                story, channel or {}, int(story.get("target_seconds") or 90),
                roster=roster, reject_ids=sorted(unknown))
            cost += retry_cost
            retry_unknown = _find_unknown_casts(retry_script, roster)
            if len(retry_unknown) < len(unknown):
                script = retry_script
                unknown = retry_unknown
        except Exception as e:
            print(f"[script] Phase 2 retry failed ({str(e)[:140]})", flush=True)

    # ── Extract characters from Phase 2 (fall back to seeded roster) ────────
    characters = [c for c in (script.get("characters") or [])
                  if isinstance(c, dict) and c.get("name") and c.get("description")]
    if not characters:
        seed_chars = [c for c in (story.get("characters") or [])
                      if isinstance(c, dict) and c.get("name") and c.get("description")]
        if seed_chars:
            characters = seed_chars
            print(f"[script] LLM omitted 'characters' — reused {len(seed_chars)} "
                  f"from the story record", flush=True)
    # If the roster is populated and Phase 2 returned no characters, seed from
    # the roster too — it's the same data, produced one call earlier.
    if not characters and roster:
        characters = [dict(c) for c in roster]
        print(f"[script] using planned roster as character set "
              f"({len(characters)} entries)", flush=True)

    # ── Reconciliation (defence in depth) ───────────────────────────────────
    characters, script, added_anchor_descriptions = await _reconcile_cast(script, characters)

    # ── Deterministic content-quality gate ───────────────────────────────────
    # Schema enforces shape; this catches semantic garbage (repeated lines,
    # wildly wrong chunk count, missing beats). Retry once with the specific
    # problems named; hard-fail if duplicates persist, because rendering a
    # video whose narration is the same line 6 times is worse than no video.
    lang = agents.script_language(story, channel or {})
    quality = _script_quality_issues(script, int(story.get("target_seconds") or 90))
    if not agents.voiceover_script_ok(script, lang):
        quality["wrong_script"] = True
    if quality:
        print(f"[script] content quality issues: {quality}", flush=True)
        try:
            retry_script, retry_cost = await agents.write_script(
                story, channel or {}, int(story.get("target_seconds") or 90),
                roster=characters, quality_nudge=quality)
            cost += retry_cost
            retry_quality = _script_quality_issues(
                retry_script, int(story.get("target_seconds") or 90))
            if not agents.voiceover_script_ok(retry_script, lang):
                retry_quality["wrong_script"] = True
            if len(retry_quality) < len(quality):
                script = retry_script
                quality = retry_quality
                print(f"[script] quality retry improved: "
                      f"{quality or 'clean'}", flush=True)
            else:
                print(f"[script] quality retry did not improve "
                      f"({retry_quality}); keeping original", flush=True)
        except Exception as e:
            print(f"[script] quality retry failed ({str(e)[:140]})", flush=True)

    if quality.get("duplicate_voiceovers") and len(quality["duplicate_voiceovers"]) >= 3:
        raise ValueError(
            f"Script has {len(quality['duplicate_voiceovers'])} duplicate "
            f"voiceovers after retry — refusing to render. Duplicates: "
            f"{[(a, b, t[:40]) for a, b, t in quality['duplicate_voiceovers'][:3]]}. "
            f"This is a model failure — retry, or switch OLLAMA_MODEL."
        )
    if quality.get("duplicate_voiceovers"):
        # a remaining duplicate line (v2: the lesson twice) is dropped rather than narrated twice
        drop = {b for _, b, _ in quality["duplicate_voiceovers"]}
        script["chunks"] = [ch for i, ch in enumerate(script.get("chunks") or []) if i not in drop]
        print(f"[script] dropped {len(drop)} chunk(s) repeating an earlier voiceover: {sorted(drop)}", flush=True)
    if quality.get("chunk_count_out_of_range"):
        actual, lo, hi = quality["chunk_count_out_of_range"]
        print(f"[script] WARNING: {actual} chunks outside expected {lo}..{hi}",
              flush=True)
    # ── Targeted fix before the blocking gates (2026-10-23): extra lessons, a preaching tail, a repeated line or a
    # fragment are rewritten scene by scene instead of losing the whole script (the local writer kept adding lessons
    # and topics were dropped) ──
    if {"too_many_lessons", "sermon_padding", "duplicate_voiceovers", "fragments", "meta_narration"} & set(quality):
        try:
            from pipeline import _auto_fix_script
            tmp = {**story, "_id": story_id, "script": script, "characters": characters}

            async def _noop(**kw):
                return None
            await _auto_fix_script(story_id, tmp, _noop, setp)
            script = tmp["script"]
            quality = _script_quality_issues(script, int(story.get("target_seconds") or 90))
            print(f"[script] targeted fix applied; remaining issues: {quality}", flush=True)
        except Exception as e:
            print(f"[script] targeted fix failed: {str(e)[:160]}", flush=True)

    # ── More than two lesson scenes, all at the END (Gemini closes with lesson, lesson, question — Vikram 2026-11-07,
    # rejected): they are commentary, not story, so the extra ones before the last two are dropped — but only when the
    # narration stays long enough without them ──
    if quality.get("too_many_lessons"):
        chunks_ = script.get("chunks") or []
        les = [i for i, ch in enumerate(chunks_) if isinstance(ch, dict) and (ch.get("beat") or "").lower() == "lesson"]
        if les and les == list(range(len(chunks_) - len(les), len(chunks_))) and len(les) > 2:
            trimmed = {**script, "chunks": chunks_[:les[0]] + chunks_[-2:]}
            tq = _script_quality_issues(trimmed, int(story.get("target_seconds") or 90))
            if "too_many_lessons" not in tq and "narration_too_short" not in tq:
                print(f"[script] dropped {len(les) - 2} extra closing lesson scene(s) {les[:-2]}", flush=True)
                script, quality = trimmed, tq

    # ── Blocking gates (2026-10-22): a script that still fails these after its rewrite is never rendered ─────
    blocking = []
    if quality.get("chunk_count_out_of_range"):
        actual, lo, hi = quality["chunk_count_out_of_range"]
        if actual < 0.75 * lo or actual > 1.35 * hi:
            blocking.append(f"{actual} scenes for a {int(story.get('target_seconds') or 90)} s video (expected {lo}-{hi})")
    for k, why in (("wrong_script", "narration not in the language's own script"), ("no_lesson", "no lesson"),
                   ("too_many_lessons", "more than two lesson scenes"), ("offensive_terms", "slur / derogatory term"),
                   ("repetitive_visuals", "repetitive scene visuals"),
                   ("sermon_padding", "preaching padding instead of story"), ("fragments", "unfinished sentences"),
                   ("meta_narration", "narration about the video/screen/narrator instead of the story"),
                   ("narration_too_short", "narration far shorter than the target length")):
        if quality.get(k):
            blocking.append(why)
    cast_bad = [x for x in agents.cast_issues(characters) if "group" in x or "almost identically" in x]
    if cast_bad:
        blocking.append("cast: " + "; ".join(cast_bad[:3]))
    # script ↔ visual consistency (2026-10-26, Hemu: three characters all named "Hemu", the prince called "Veer" in
    # 17 visuals) — the image model would draw three Hemus and a stranger
    from services import script_consistency
    bad = [x for x in script_consistency.check({**story, "characters": characters}, script.get("chunks") or [], fix=False)
           if x.get("blocking")]
    if bad:
        blocking.append("consistency: " + "; ".join(x["detail"] for x in bad)[:300])
    if blocking:
        raise ScriptRejected("; ".join(blocking))

    # ── Cast follows the scene prompt (review 2026-10-21: a prompt about Kartikeya had cast Ganesha/Parvati/Shiva) ──
    from services import scene_direction
    probe = {"characters": characters}
    for ch in script.get("chunks") or []:
        if not isinstance(ch, dict):
            continue
        named = [i for i in scene_direction.mentioned(probe, f"{ch.get('video_prompt', '')} {ch.get('visual', '')}") if i]
        if named and set(named) != set(ch.get("cast") or []):
            ch["cast"] = named[:4]

    # ── Final gate: after reconciliation there must be no unknown IDs ───────
    remaining = _find_unknown_casts(script, characters)
    if remaining:
        raise ValueError(
            f"Script generation produced cast IDs unknown to the roster even "
            f"after reconciliation: {sorted(remaining)}. "
            f"Roster: {[c.get('id') for c in characters]}. "
            f"This is a model failure — retry, or switch OLLAMA_MODEL."
        )

    # ── Empty-visual gate ───────────────────────────────────────────────────
    empty = _find_empty_visuals(script)
    if empty:
        print(f"[script] {len(empty)} chunk(s) have empty visual: {empty} — "
              f"filling from voiceover", flush=True)
        for i in empty:
            ch = script["chunks"][i]
            voice = (ch.get("voiceover") or "").strip()
            beat = ch.get("beat") or "story"
            seed = voice.split(".")[0].split("?")[0].strip()[:200]
            ch["visual"] = (f"{beat.capitalize()} scene. {seed}"
                            if seed else f"{beat.capitalize()} scene.")
            if not (ch.get("video_prompt") or "").strip():
                ch["video_prompt"] = ch["visual"]
        print(f"[script] filled {len(empty)} empty visual(s)", flush=True)

    # ── Cast-metadata drift fix (one batched LLM call) ──────────────────────
    try:
        await _fix_cast_metadata(script, characters)
    except Exception as e:
        print(f"[script] cast metadata fix failed ({str(e)[:140]}) — "
              f"keeping existing cast", flush=True)


    # ── Sheet + anchor ──────────────────────────────────────────────────────
    raw_sheet = script.get("character_sheet")
    if isinstance(raw_sheet, str) and raw_sheet.strip():
        print("[script] LLM returned character_sheet as a string; "
              "normalizing to {anchor}", flush=True)
    cs = _as_sheet_dict(raw_sheet)

    current_sheet = _as_sheet_dict(story.get("character_sheet"))
    if current_sheet.get("locked") and (current_sheet.get("anchor") or "").strip():
        anchor = current_sheet["anchor"]
    elif (cs.get("anchor") or "").strip():
        anchor = cs["anchor"]
        for extra in added_anchor_descriptions:
            anchor = (anchor.rstrip("; ") + "; " + extra).strip("; ")
    elif characters:
        anchor = "; ".join(f"{c['name']}: {c['description']}" for c in characters)
    else:
        anchor = ""

    if not characters and not anchor.strip():
        raise ValueError("Script generation returned no character descriptions — "
                         "retry, or check the LLM output.")
    script["character_sheet"] = {**cs, "anchor": anchor}

    # director's storyboard: visible event, blocking, props, shot grammar, motion beats (bounded; never blocks)
    from services import director
    board = await director.storyboard({**story, "characters": characters}, script.get("chunks") or [])
    script["director"] = board
    print(f"[script] director storyboard: {board}", flush=True)
    _apply_multishot(story, script, characters)
    fixed = scene_direction.reconcile_cast({"characters": characters}, script.get("chunks") or [])
    if fixed:
        print(f"[script] cast reconciled with the shot text after storyboard/multi-shot: shots {fixed}", flush=True)
    titles = {k: str(script.get(k) or "")[:200] for k in ("title_hindi", "title_english")
              if script.get(k) and not story.get(k)}  # untitled (autopilot / prompt) stories take the script's title
    if not (story.get("title_hindi") or story.get("title_english") or titles):
        titles = await _make_titles(script)
    update = {
        **titles,
        "script": script,
        "status": "script_ready",
        "stage": "Script ready",
        "characters": characters,
        "character_sheet": {
            "anchor": anchor,
            "text": anchor,
            "locked": bool(current_sheet.get("locked")),
            "version": int(current_sheet.get("version") or 1),
        },
        "updated_at": utcnow(),
    }
    await db.stories.update_one(
        {"_id": story_id},
        {"$set": update, "$inc": {"cost.llm": round(cost, 5),
                                  "cost.total": round(cost, 5)}},
    )
    await _apply_character_library(story_id)






async def run_script_segment_job(job, setp):
    story_id = job["ref_id"]
    story = await db.stories.find_one({"_id": story_id})
    if not story:
        raise RuntimeError("story not found")
    channel = await db.channels.find_one({"_id": story["channel_id"]})
    await db.stories.update_one(
        {"_id": story_id},
        {"$set": {"status": "scripting",
                  "stage": "Segmenting your script (local CPU LLM)", "error": ""}},
    )
    await setp(20, "Reading & segmenting your script")
    # Count explicit scene headers so the LLM produces one chunk per scene
    # instead of compressing. Falls back to duration-based chunking if the
    # source has no structure.
    from script_parser import count_scene_markers
    preserve = count_scene_markers(story.get("source_text") or "")
    if preserve >= 3:
        print(f"[segment] source has {preserve} scene markers — "
              f"asking LLM for {preserve} chunks, no merging", flush=True)
    data, cost = await agents.segment_script(
        story, channel or {}, int(story.get("target_seconds") or 90),
        preserve_scenes=preserve)

    chunks = [c for c in (data.get("chunks") or []) if isinstance(c, dict)][:MAX_SCENES]
    for c in chunks:
        if isinstance(c.get("cast"), str):
            c["cast"] = [c["cast"]]
        elif not isinstance(c.get("cast"), list):
            c.pop("cast", None)
    characters = [c for c in (data.get("characters") or [])
                  if isinstance(c, dict) and c.get("name") and c.get("description")]
    cs = data.get("character_sheet") if isinstance(data.get("character_sheet"), dict) else {}
    anchor = (cs.get("anchor") or "").strip() or "; ".join(
        f"{c['name']}: {c['description']}" for c in characters)
    script = {
        "chunks": chunks,
        "character_sheet": {"anchor": anchor},
        "segmented_from_script": True,
        "production_notes": "",
    }
    await setp(80, f"Structured into {len(chunks)} scenes")
    title = (data.get("title") or "").strip()
    _apply_multishot(story, script, characters)
    update = {
        "script": script,
        "status": "script_ready",
        "stage": f"Segmented into {len(chunks)} scenes — ready to render",
        "characters": characters,
        "character_sheet": {"anchor": anchor, "text": anchor,
                            "locked": bool(anchor),
                            "visuals_stale": False, "version": 1},
        "updated_at": utcnow(),
    }
    if title and not (story.get("title_english") or "").strip():
        update["title_english"] = title[:100]
        update["title_hindi"] = title
    await db.stories.update_one(
        {"_id": story_id},
        {"$set": update, "$inc": {"cost.llm": round(cost, 5),
                                  "cost.total": round(cost, 5)}},
    )
    await _apply_character_library(story_id)






async def run_produce_job(job, setp):
    from pipeline import StoryHeld, StoryRejected, produce_video
    from services import story_dedup
    if await story_dedup.block_if_duplicate(job["ref_id"], "before rendering", judge=False):
        return  # the same story was already made (owner 2026-11-28) — archived, never rendered again
    try:
        await produce_video(job["ref_id"], setp, job_id=job["_id"])
    except StoryRejected as e:
        await _story_rejected(job, e)
    except StoryHeld as e:
        await _story_held(job, e, setp)


async def run_prepare_job(job, setp):
    """Fact check / storyline / virality for a script_ready story while another video renders (pipeline.prepare_script).
    The story stays script_ready; the render that picks it up later starts drawing at once."""
    from pipeline import StoryRejected, prepare_script
    from services import story_dedup
    if await story_dedup.block_if_duplicate(job["ref_id"], "before the script checks", judge=False):
        return
    try:
        done = await prepare_script(job["ref_id"], setp)
        try:  # voices decided ahead too: marking who speaks waits on the shared CPU model, never on the render's GPU
            from pipeline import _load_channel, _load_story, _voice_cast
            s = await _load_story(job["ref_id"])
            if s and (s.get("script") or {}).get("chunks"):
                await setp(95, "Casting the narrator and character voices")
                await _voice_cast(s, await _load_channel(s))
        except Exception as e:
            print(f"[prepare] voice cast deferred to the render: {str(e)[:160]}", flush=True)
        await setp(100, "Script prepared — ready to render" if done else "Nothing to prepare")
    except StoryRejected as e:
        await _story_rejected(job, e)


async def _story_held(job, e, setp):
    """The render contract failed before any scene was drawn (services/preflight): the story waits with the reasons —
    nothing is drawn wrong, the script is kept, and the owner is told (2026-10-28)."""
    reasons = "; ".join(e.problems)
    await db.stories.update_one({"_id": job["ref_id"]}, {"$set": {
        "status": "needs_rework", "stage": f"Held before drawing: {reasons[:300]}", "error": reasons[:1000],
        "media.preflight": {"ok": False, "problems": e.problems, "at": utcnow().isoformat()}}})
    await setp(None, f"Held before drawing: {reasons[:200]}")
    try:
        import health
        s = await db.stories.find_one({"_id": job["ref_id"]}, {"title_english": 1})
        health.telegram(f"⏸ “{(s or {}).get('title_english') or job['ref_id']}” held before drawing — "
                        f"{reasons[:600]}")
    except Exception:
        pass


async def _story_rejected(job, e):
    """Broken storyline (or facts, 2026-11-11) even after a targeted fix: nothing is rendered; the autopilot writes ONE
    fresh script. The message names the actual check (the reason starts with "storyline:" / "fact check …")."""
    await db.stories.update_one({"_id": job["ref_id"]}, {"$set": {"status": "script_failed",
                                                                  "stage": f"Rejected before rendering: {str(e)[:200]}"}})
    try:
        import health
        s = await db.stories.find_one({"_id": job["ref_id"]}, {"title_english": 1, "autopilot_rescripted": 1,
                                                                "autopilot_rescripts": 1})
        done = int((s or {}).get("autopilot_rescripts") or (1 if (s or {}).get("autopilot_rescripted") else 0))
        mx = int(os.environ.get("MAX_RESCRIPTS", "2"))
        nxt = ("Its fresh scripts are used up, so the topic is dropped." if done >= mx
               else f"The autopilot checks the topic and writes fresh script {done + 1}/{mx}.")
        health.telegram(f"🚫 Script rejected before rendering — “{(s or {}).get('title_english') or job['ref_id']}”: "
                        f"{str(e)[:200]}. {nxt}")
    except Exception:
        pass


async def run_segment_fix_job(job, setp):
    from pipeline import apply_stills, regenerate_segment
    payload = job.get("payload") or {}
    if "targeted_recovery" in payload:
        from services.targeted_recovery import run
        await run(job, setp)
        return
    if "stills" in payload:
        options = {"auto_followup": True} if payload.get("auto_followup") else {}
        await apply_stills(job["ref_id"], payload["stills"], setp, **options)
        return
    await regenerate_segment(job["ref_id"], int(payload.get("index", 0)), setp,
                             kind=str(payload.get("kind") or "all"),
                             notes=str(payload.get("notes") or ""), payload=payload.get("edit") or {})


async def run_recompile_job(job, setp):
    from pipeline import recompile
    await recompile(job["ref_id"], setp)


async def run_edit_request_job(job, setp):
    from pipeline import apply_review_edits
    notes = str((job.get("payload") or {}).get("notes") or "").strip()
    await apply_review_edits(job["ref_id"], notes, setp)


async def run_improve_job(job, setp):
    from pipeline import StoryRejected, improve_video
    try:
        await improve_video(job["ref_id"], setp, job_id=job["_id"])
    except StoryRejected as e:  # 2026-10-25: uncaught here it left Savitri "rendering" with no job for 6 h
        await _story_rejected(job, e)


def _duration_sec(path) -> float:
    import subprocess
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        return float(out)
    except Exception:
        return 0.0


async def run_publish_job(job, setp):
    import asyncio as _aio
    from db import db
    from models import utcnow
    from services import social

    story_id = job["ref_id"]
    platform = (job.get("payload") or {}).get("platform", "youtube")
    story = await db.stories.find_one({"_id": story_id})
    if not story:
        raise RuntimeError("story not found")
    if story["status"] not in ("approved", "published"):
        raise RuntimeError("story must be approved by human review before publishing")
    final = story.get("media", {}).get("final")
    if not final:
        raise RuntimeError("no final video rendered")
    from services.ocr import MEDIA_ROOT
    from services.full_story_short import publish_asset
    video_path, final, aspect = publish_asset(story, MEDIA_ROOT)
    if not video_path.exists():
        raise RuntimeError("final video file missing on disk")
    from services.daily_publish import published
    if published(story, (job.get("payload") or {}).get("publisher_id") or "", platform, exact=True) \
            and not (job.get("payload") or {}).get("force"):
        # 2026-10-25: two clicks 46 s apart put Garuda on the channel twice
        raise RuntimeError(f"already published to {platform} on this account — not uploading it again")

    meta = story.get("metadata", {})
    title = meta.get("title") or story.get("title_english") or story.get("title_hindi", "Story")
    # AI disclosure is YouTube's "altered or synthetic content" upload flag (services/social.yt_upload), not
    # description text (owner 2026-10-25)
    desc = meta.get("description", "")
    tags = meta.get("hashtags", [])
    channel = await db.channels.find_one({"_id": story["channel_id"]})
    base = os.environ.get("PUBLIC_BASE_URL") or ""

    await setp(30, f"Uploading to {platform}")
    if platform == "youtube":
        if not social.cred_status()["youtube"]:
            raise RuntimeError("The publishing account's YouTube channel is not connected — "
                               "connect it in Settings → Integrations")
        thumb = MEDIA_ROOT / "thumbs" / f"{story_id}.jpg"
        result = await _aio.to_thread(
            social.yt_upload, video_path, title, desc, tags,
            bool((channel or {}).get("is_kids")), thumb,
            shorts=aspect == "9:16")
    elif platform == "instagram":
        if not social.cred_status()["instagram"]:
            raise RuntimeError("The story owner's Instagram account is not connected — add a "
                               "long-lived access token + user ID in Settings → Integrations")
        if not base:
            raise RuntimeError("PUBLIC_BASE_URL not set — Instagram needs a public video URL")
        # Media requires a session; Instagram fetches via expiring signed links instead.
        from auth import sign_media_path
        video_url = f"{base.rstrip('/')}{sign_media_path(final.split('?')[0])}"
        thumb_url = f"{base.rstrip('/')}{sign_media_path(f'/api/media/thumbs/{story_id}.jpg')}"
        caption = f"{title}\n\n{desc}\n\n" + " ".join(f"#{t}" for t in tags[:12])
        result = await _aio.to_thread(social.ig_publish, video_url, caption, thumb_url)
    elif platform == "facebook":
        if not social.cred_status()["facebook"]:
            raise RuntimeError("The publishing account's Facebook Page is not connected — "
                               "connect it in Settings → Integrations")
        if not base:
            raise RuntimeError("PUBLIC_BASE_URL not set — Facebook needs a public video URL")
        from auth import sign_media_path
        video_url = f"{base.rstrip('/')}{sign_media_path(final.split('?')[0])}"
        caption = f"{title}\n\n{desc}\n\n" + " ".join(f"#{t}" for t in tags[:12])
        # Facebook Reels take 9:16 videos of 3-90 s; anything else goes up as a regular Page video
        reel = aspect == "9:16" and 3 <= _duration_sec(video_path) <= 90
        result = await _aio.to_thread(social.fb_publish, video_url, caption, title, reel)
    else:
        raise RuntimeError(f"unknown platform {platform}")

    publisher = (job.get("payload") or {}).get("publisher_id")
    if publisher:  # a shared video on another account's channel: recorded per publisher, the owner's status untouched
        await db.stories.update_one({"_id": story_id}, {"$set": {
            f"publish_by.{publisher}.{platform}": {**result, "published_at": utcnow().isoformat()}}})
    else:
        await db.stories.update_one({"_id": story_id}, {"$set": {
            f"publish.{platform}": {**result, "published_at": utcnow().isoformat()},
            "status": "published", "stage": f"Published to {platform}",
            "updated_at": utcnow()}})
    await setp(95, f"Published to {platform}")


async def run_engagement_job(job, setp):
    from services import engagement
    summary = await engagement.sync_once()
    await setp(90, f"engagement: {summary.get('fetched', 0)} fetched, "
                   f"{summary.get('drafts', 0)} drafts awaiting approval")


async def run_news_job(job, setp):
    import time as _time
    from db import db
    from models import Story, utcnow
    from services import news
    from job_queue import enqueue

    if ((await db.settings.find_one({"key": "scheduler"})) or {}).get("news_paused"):
        await setp(100, "news paused by the owner (settings.scheduler.news_paused)")
        return
    channel = await db.channels.find_one({"key": "public_interest"})
    if not channel:
        raise RuntimeError("public_interest channel missing")
    items = await news.fetch_items()
    await setp(20, f"{len(items)} items fetched")
    today = utcnow().strftime("%Y-%m-%d")
    deadline = _time.time() + 6 * 60
    created, deferred = 0, 0
    budget = items[:14]
    for i, item in enumerate(budget):
        if _time.time() > deadline:
            deferred = len(budget) - i
            await setp(60, f"quota window reached — {deferred} items deferred to next run")
            break
        try:
            verdict = await news.triage_item(item, channel)
        except Exception as e:
            deferred += 1
            print(f"[news] triage deferred: {str(e)[:100]}")
            continue
        approved = bool(verdict.get("approved"))
        existing = await db.stories.count_documents({"source_url": item["link"]})
        if existing:
            continue
        story = Story(
            book_id=f"news-{today}", channel_id=channel["_id"],
            title_hindi=verdict.get("story_title", ""),
            title_english=item["title"][:150],
            source=f"{item['source']} · {item['published']}",
            page_start=0, page_end=0,
            category=verdict.get("category", "News") if approved else "Rejected",
            setting="", conflict="", twist="", climax="", resolution="",
            moral="", emotional_tone="Informative", target_audience="General",
            visual_style="clean broadcast news style",
            source_url=item["link"],
            policy={"approved": approved, "reason": verdict.get("reason", ""),
                    "summary": verdict.get("summary", ""), "query": item["query"]},
            status="draft",
        )
        await db.stories.insert_one(story.to_mongo())
        created += 1
        await setp(20 + int((i + 1) / max(len(budget), 1) * 70),
                   f"triaged {i + 1}/{len(budget)} ({created} approved)")
    await setp(95, f"{created} approved, {deferred} deferred (quota-safe)")


async def run_translate_job(job, setp):
    """Language version: translate the source story's narration; visuals were linked at creation."""
    import copy
    from services import agents
    from services.render_opts import LANG_NAMES

    story = await db.stories.find_one({"_id": job["ref_id"]})
    src = await db.stories.find_one({"_id": (story or {}).get("source_story_id")})
    if not story or not src:
        raise RuntimeError("language version or its source story no longer exists")
    lang = (story.get("render") or {}).get("language") or "en"
    name = LANG_NAMES.get(lang, lang)
    await setp(10, f"Translating narration to {name}")
    data, cost = await agents.translate_script(src, name)
    chunks = copy.deepcopy((src.get("script") or {}).get("chunks") or [])
    for c, vo in zip(chunks, data["voiceovers"]):
        c["voiceover"] = vo
    script = {**(src.get("script") or {}), "chunks": chunks, "imported_verbatim": True,
              "translated_from": src["_id"], "language": lang}
    title = data["title"] or f"{src.get('title_english') or src.get('title_hindi', '')} ({name})"
    await db.stories.update_one({"_id": story["_id"]}, {
        "$set": {"script": script, "status": "script_ready", "title_hindi": title, "title_english": title[:100],
                 "stage": f"{name} narration ready — visuals reused from the original", "updated_at": utcnow()},
        "$inc": {"cost.llm": round(cost, 5), "cost.total": round(cost, 5)}})
    await setp(100, "Translated")


async def run_variants_job(job, setp):
    """Alternative hooks + thumbnail texts (stored on story.variants; never changes the story status)."""
    from services import agents

    sid = job["ref_id"]
    story = await db.stories.find_one({"_id": sid})
    try:
        channel = await db.channels.find_one({"_id": story["channel_id"]}) or {}
        await setp(20, "Writing hook and thumbnail variants")
        data, _ = await agents.make_variants(story, channel)
        await db.stories.update_one({"_id": sid}, {"$set": {"variants": {**data, "status": "ready", "at": utcnow()}}})
    except Exception as e:
        await db.stories.update_one({"_id": sid}, {"$set": {"variants": {"status": "failed", "error": str(e)[:300],
                                                                          "at": utcnow()}}})
        raise


async def run_character_portrait_job(job, setp):
    from services import character_library
    payload = job.get("payload") or {}
    cid = job["ref_id"]

    async def note(text):
        await setp(None, text)
    await db.characters.update_one({"_id": cid}, {"$set": {"portrait_status": "rendering"}})
    try:
        await setp(10, "Rendering the reference portrait on the studio GPU")
        style_key = str(payload.get("style_key") or "")
        if style_key:  # the per-art-style portrait the stills use (2026-11-11: gods redrawn without their mounts)
            from services import render_opts
            style = render_opts.ART_STYLES.get(style_key) or style_key
        else:
            style = payload.get("style", "")
        path = await character_library.generate_portrait(cid, style, int(payload.get("seed") or 0), note=note)
        if style_key and path:
            import shutil
            from services import assets
            c = await db.characters.find_one({"_id": cid})
            dest = character_library._dir(c["owner_id"]) / f"{cid}_{style_key}.png"
            if dest.exists():
                shutil.copyfile(dest, dest.with_name(f"{dest.stem}.before_{utcnow():%Y%m%d%H%M}.png"))  # keep the old one
            shutil.copyfile(path, dest)
            cut = dest.with_name(f"{dest.stem}_cut.png")
            res = await asyncio.to_thread(assets._cutout, dest, cut)
            await db.characters.update_one({"_id": cid}, {"$set": {
                f"portraits.{style_key}": str(dest), **({f"cutouts.{style_key}": str(cut)} if res.get("ok") else {})}})
        await setp(100, "Portrait ready")
    except Exception as e:
        await db.characters.update_one({"_id": cid}, {"$set": {"portrait_status": "failed", "portrait_error": str(e)[:300]}})
        raise


async def run_face_refs_job(job, setp):
    """Build the reference face set, then redraw the library characters in payload.redraw from set faces."""
    from services import face_refs
    if not face_refs.ENABLED:
        raise RuntimeError("the reference-face system is turned off (owner 2026-10-27); set FACE_REFS=1 to use it")
    payload = job.get("payload") or {}
    style = payload.get("style") or "painterly_cinematic"

    async def note(text):
        await setp(None, text)
    await setp(5, "Reference face set")
    built = await face_refs.build_set(style, note=note)
    from services import life_stages
    cal = await life_stages.calibration()
    if not cal.get("calibrated") or payload.get("recalibrate"):
        await setp(40, "Age calibration (identity across life stages)")
        cal = await life_stages.calibrate(style, note=note)
    redrawn = []
    if payload.get("redraw"):
        await setp(60, "Redrawing library characters from set faces")
        redrawn = await face_refs.redraw_library(payload["redraw"], style, note=note)
    await db.jobs.update_one({"_id": job["_id"]}, {"$set": {"result": {"set": built, "age_calibration": cal,
                                                                       "redrawn": redrawn}}})
    await setp(100, f"Face set {built.get('kept')} faces; redrawn {len([r for r in redrawn if 'portrait' in r])}")


async def run_restage_job(job, setp):
    """Owner 2026-10-26: redraw a finished story's other-age scenes with the life-stage cast (services/life_stages):
    the earlier single "old" variants are dropped, the cast is rebuilt (stage portraits with their own costumes and the
    identity gate), and every scene showing a character at another age is re-made by auto-repair (fresh still through
    the scene review incl. the life-stage check, new animation, recompile, final gate)."""
    from pipeline import StoryHeld
    try:
        await _restage(job, setp)
    except StoryHeld as e:
        await _story_held(job, e, setp)


async def _restage(job, setp):
    from pipeline import StoryHeld, auto_repair, _load_channel, _load_story
    from services import cast_builder, preflight
    sid = job["ref_id"]
    story = await _load_story(sid)
    chars = story.get("characters") or []
    # only LEGACY older selves (made before life stages: no "stage") are dropped and remade. A stage the story already
    # plans (the owner's 48-year-old Arjuna, "Vishwamitra in austerity") is kept with its description and scenes —
    # dropping it left nothing to draw (2026-10-28)
    base_of = {c["id"]: c["age_of"] for c in chars if c.get("age_of") and not c.get("stage")}
    chunks = story["script"]["chunks"]
    # owner-requested extra scenes (story.restage_edits {"<0-based>": {visual, video_prompt, cast}}) — kept off the
    # chunks until now so a render still finishing cannot overwrite them; the narration is never touched
    extra = set()
    for k, ed in (story.get("restage_edits") or {}).items():
        i = int(k)
        if i < len(chunks):
            chunks[i].update({f: v for f, v in ed.items() if f in ("visual", "video_prompt", "cast")})
            chunks[i].pop("safe_shot", None)
            extra.add(i)
    for ch in chunks:
        ch["cast"] = list(dict.fromkeys(base_of.get(x, x) for x in ch.get("cast") or []))
    refs = {k: v for k, v in (story.get("library_refs") or {}).items() if k not in base_of}
    states = {k: v for k, v in (story.get("age_states") or {}).items() if k not in base_of}
    story.update(characters=[c for c in chars if c.get("id") not in base_of], library_refs=refs, age_states=states)
    await db.stories.update_one({"_id": sid}, {"$set": {"characters": story["characters"], "library_refs": refs,
                                                        "script.chunks": chunks, "age_states": states,
                                                        "media.auto_repairs": 0, "status": "rendering",
                                                        "stage": "Life stages: rebuilding the cast"}})

    async def note(text):
        await setp(None, text)
    await setp(3, "Life stages: rebuilding the cast")
    report = await cast_builder.build(story, note=note, look_alikes=False)
    story = await _load_story(sid)
    # the same render contract as a new render: nothing is redrawn from a cast that is not complete
    from services import portrait_qc
    problems = preflight.check(story, story["script"]["chunks"], await _load_channel(story), report=report) + \
        await portrait_qc.problems(story, story["script"]["chunks"], drop=True)
    if problems:  # one repair: rejected portraits were dropped, the cast builder draws them again
        report = await cast_builder.build(story, note=note, look_alikes=False)
        story = await _load_story(sid)
        problems = preflight.check(story, story["script"]["chunks"], await _load_channel(story), report=report) + \
            await portrait_qc.problems(story, story["script"]["chunks"])
    if problems:
        raise StoryHeld(problems)
    from services import script_consistency
    issues = script_consistency.check(story, story["script"]["chunks"], fix=True)
    await db.stories.update_one({"_id": sid}, {"$set": {"media.consistency": issues, "script.chunks": story["script"]["chunks"]}})
    bad = [x for x in issues if x["kind"] == "description" and x["character"] in (story.get("age_states") or {})]
    if bad:  # a stage portrait described against its own age is never drawn into scenes
        raise RuntimeError(f"restage stopped: {bad}")
    scenes = sorted({i for v in (story.get("age_states") or {}).values() for i in v} | extra)
    # the redrawn scenes get fresh one-moment still text for their NEW cast (old selves, scene edits) — the single-scene
    # redraw path reuses the stored text, which still named the young cast and carried the old contradictions
    from services import frame_text
    await setp(8, "Writing the still moment for each redrawn scene")
    done = await frame_text.apply(story, story["script"]["chunks"], only=set(scenes))
    await db.stories.update_one({"_id": sid}, {"$set": {"script.chunks": story["script"]["chunks"]}})
    print(f"[restage] {sid}: cast {report.get('age_variants')} — still text rewritten for {len(done)} — redrawing "
          f"scenes {[i + 1 for i in scenes]}", flush=True)
    await auto_repair(sid, setp, {"visual": scenes})


async def run_audit_recheck_job(job, setp):
    from pipeline import quality_gate

    sid = job["ref_id"]
    story = await db.stories.find_one({"_id": sid, "status": {"$in": ["in_review", "needs_rework"]},
                                     "hold": {"$ne": True}})
    if not story:
        return
    media = story.get("media") or {}
    retry = media.get("audit_retry") or {}
    payload = job.get("payload") or {}
    if (media.get("final_stale") or not retry or retry.get("final") != media.get("final")
            or retry.get("final") != payload.get("final") or retry.get("attempt") != payload.get("attempt")):
        return
    await setp(5, "Auditing the current cut with Gemini")
    await quality_gate(sid, allow_repair=bool(retry.get("allow_repair")), audit_attempt=retry["attempt"],
                       run_gemini=True, audit_progress=setp)


async def run_recover_job(job, setp):
    from pipeline import quality_gate, auto_repair, recompile
    sid = job["ref_id"]
    await setp(5, "Rechecking current video")
    report = await quality_gate(sid, allow_repair=False, run_gemini=True)
    if report.get("ok"):
        return
    repair = report.get("repair") or {}
    if repair.get("rebuild"):
        await recompile(sid, setp)
        return
    story = await db.stories.find_one({"_id": sid})
    from services.recovery import plan
    decision = plan(story)
    if decision["action"] == "improve":
        from pipeline import improve_video
        await improve_video(sid, setp)
        return
    if any(repair.get(k) for k in ("visual", "voice", "recheck", "text", "motion")):
        await auto_repair(sid, setp, repair)
    else:
        await db.stories.update_one({"_id": sid}, {"$set": {"media.recovery": decision,
            "stage": "Needs correction: " + "; ".join(report.get("blocking") or ["verification failed"])}})


async def run_auto_repair_job(job, setp):
    from pipeline import auto_repair
    await auto_repair(job["ref_id"], setp, (job.get("payload") or {}).get("repair") or {})


async def run_cut_shorts_job(job, setp):
    """Shorts cut from an uploaded video on the CPU (services/shorts_cut)."""
    from services import shorts_cut
    rows = await shorts_cut.make(job["ref_id"], setp)
    await setp(95, f"{sum(1 for r in rows if r['status'] == 'ready')} Short(s) ready"
                   + (f", {sum(1 for r in rows if r['status'] != 'ready')} failed their check" if rows else ""))


async def run_publish_short_job(job, setp):
    from services import shorts_cut
    p = job.get("payload") or {}
    await setp(30, f"Uploading Short {p.get('n')}")
    res = await shorts_cut.upload(job["ref_id"], int(p.get("n") or 0), p.get("publisher_id") or "")
    try:
        import health
        health.telegram(f"🎬 Short uploaded: {res.get('url')}")
    except Exception:
        pass
    await setp(95, f"Short up: {res.get('url')}")


async def run_subtitles_job(job, setp):
    """Hindi + English caption tracks for an uploaded video (services/subtitles)."""
    from services import subtitles
    await setp(20, "Timing and translating subtitles")
    try:
        ids = await subtitles.make_and_upload(job["ref_id"], (job.get("payload") or {}).get("publisher_id") or "")
    except Exception as e:
        # never retried forever (2026-11-21: a 404 video was queued again on every autopilot tick): a video YouTube
        # does not find, or three failed attempts, is marked so the tick moves on to the next video
        s = await db.stories.find_one({"_id": job["ref_id"]}, {"media.subtitles_attempts": 1}) or {}
        n = int((s.get("media") or {}).get("subtitles_attempts") or 0) + 1
        upd = {"media.subtitles_attempts": n}
        if "404" in str(e) or n >= 3:
            upd["media.subtitles"] = {"error": str(e)[:300], "gave_up_after": n}
        await db.stories.update_one({"_id": job["ref_id"]}, {"$set": upd})
        raise
    await setp(95, f"Subtitles uploaded: {', '.join(ids)}")


def register_all():
    from job_queue import register
    register("ocr", run_ocr_job)
    register("segment", run_segment_job)
    register("script", run_script_job)
    register("script_segment", run_script_segment_job)
    register("produce", run_produce_job)
    register("prepare", run_prepare_job)
    register("segment_fix", run_segment_fix_job)
    register("recompile", run_recompile_job)
    register("edit_request", run_edit_request_job)
    register("publish", run_publish_job)
    from services.full_story_short import prepare as prepare_full_story_edition
    register("full_story_edition", prepare_full_story_edition)
    register("cut_shorts", run_cut_shorts_job)
    register("publish_short", run_publish_short_job)
    register("subtitles", run_subtitles_job)
    register("improve", run_improve_job)
    register("engagement", run_engagement_job)
    register("translate", run_translate_job)
    register("variants", run_variants_job)
    register("news", run_news_job)
    register("character_portrait", run_character_portrait_job)
    register("auto_repair", run_auto_repair_job)
    register("recover", run_recover_job)
    register("audit_recheck", run_audit_recheck_job)
    register("face_refs", run_face_refs_job)
    register("restage", run_restage_job)