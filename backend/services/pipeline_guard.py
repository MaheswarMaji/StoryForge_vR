"""Shape-tolerant adapters for LLM output.

Every LLM field that feeds a downstream consumer goes through one of these
normalizers, so a valid-but-differently-shaped response (dict vs string,
list vs single value, missing optional keys, wrong field name) never kills
a stage.

This mirrors what pipeline.py already does for its non-critical stages
(_qa_pass, _metadata_pass): catch, log, return a sane fallback, continue.
The point is to extend that philosophy to every LLM boundary — a single
bad response should never stop a 10-minute render.
"""
from __future__ import annotations

import re


def _clean(s):
    return re.sub(r"\s+", " ", str(s)).strip()


# ── primitives ───────────────────────────────────────────────────────────────

def as_dict(value, anchor_key="anchor"):
    """Accept dict, string, or nothing. Return a dict."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        return {anchor_key: value.strip()}
    return {}


def as_list_of_dicts(value, required_keys=()):
    """Filter a list to entries that are dicts containing every required key."""
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if not isinstance(item, dict):
            continue
        if all(_clean(item.get(k)) for k in required_keys):
            out.append(item)
    return out


def as_string_list(value):
    """Accept a string (wrap in list), a list of strings, or nothing."""
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if isinstance(value, list):
        return [s for s in value if isinstance(s, str) and s.strip()]
    return []


# ── domain normalizers ───────────────────────────────────────────────────────

def normalize_script(script, story):
    """Fix the shape of the script dict returned by write_script.

    Handles the deviations we've actually seen:
      * character_sheet as a plain string instead of {"anchor": "..."}
      * characters missing or containing incomplete entries
      * chunks with cast as a bare string instead of a list
      * chunks missing voiceover or visual (dropped)
      * top-level 'script' being a string (fatal — caller must handle)
    """
    if isinstance(script, list):
        # a bare list (2026-10-22): the script wrapped in a one-item list, or just the scene list
        if len(script) == 1 and isinstance(script[0], dict) and not "voiceover" in script[0]:
            script = script[0]
        elif script and all(isinstance(x, dict) for x in script) and any("voiceover" in x for x in script):
            print("[script] reply was a bare scene list — accepted as chunks", flush=True)
            script = {"chunks": script}
    if not isinstance(script, dict):
        raise ValueError(
            f"write_script returned {type(script).__name__}, expected dict"
        )

    script = dict(script)
    script["character_sheet"] = as_dict(script.get("character_sheet"))

    script["characters"] = as_list_of_dicts(
        script.get("characters"), required_keys=("name", "description")
    )

    raw_chunks = script.get("chunks")
    if not raw_chunks:
        # the scene list under another name: Gemini answered with "clip_scenes" (a story field it saw in the prompt) and
        # 24 good scenes became a 0-scene script that the gates rejected (2026-10-22)
        for alt in ("clip_scenes", "scenes", "shots", "segments", "script_chunks", "chunk_list"):
            v = script.get(alt)
            if isinstance(v, list) and v and all(isinstance(x, dict) for x in v) and any("voiceover" in x for x in v):
                print(f"[script] scene list returned as {alt!r} — accepted as chunks", flush=True)
                raw_chunks = v
                break
        if not raw_chunks and isinstance(script.get("script"), dict):
            raw_chunks = script["script"].get("chunks")
    chunks = []
    for c in raw_chunks or []:
        if not isinstance(c, dict):
            continue
        if not _clean(c.get("voiceover")) and not _clean(c.get("visual")):
            continue
        c = dict(c)
        c["cast"] = as_string_list(c.get("cast"))
        chunks.append(c)
    script["chunks"] = chunks

    return script


def normalize_metadata(meta, story, channel):
    """Fall back to story fields when the metadata LLM misbehaves."""
    if not isinstance(meta, dict):
        meta = {}
    title = _clean(meta.get("title")) or _clean(story.get("title_english")) \
        or _clean(story.get("title_hindi")) or "Untitled"
    desc = _clean(meta.get("description")) or _clean(story.get("moral")) or title
    tags = as_string_list(meta.get("hashtags"))[:18] or [
        "stories", "india", "mythology", "shorts"
    ]
    thumb = _clean(meta.get("thumbnail_text")) or title[:40]
    # a book story names its place in the scripture (owner 2026-12-04: "mention skandha and adhyay to keep it
    # authentic"): the full source as the description's first line, the short form at the end of the title
    from services import book_source
    ref = story.get("source_ref") if isinstance(story.get("source_ref"), dict) else {}
    full, tag = book_source.viewer_label(ref), book_source.title_tag(ref)
    if full and full not in desc:
        desc = f"📖 {full}\n\n{desc}"
    if tag and tag not in title:
        title = f"{title[:95 - len(tag) - 3].rstrip(' |-–:')} | {tag}"
    return {"title": title[:95], "description": desc, "hashtags": tags,
            "thumbnail_text": thumb[:60]}


def normalize_qa(qa):
    """Accept whatever shape; downstream only reads .passed/.score/checks."""
    if not isinstance(qa, dict):
        qa = {}
    score = qa.get("score") if isinstance(qa.get("score"), (int, float)) else None
    if score is not None and score > 10:   # the model sometimes scores 0-100 ("79.0 / 10" on Garuda, 2026-10-25)
        score = round(score / 10, 1)
    checks = as_list_of_dicts(qa.get("checks"), required_keys=("name",))
    passed = qa.get("passed") if isinstance(qa.get("passed"), bool) else None
    if passed is None and score is not None:   # no verdict given: the report's own rule (score ≥7, no failed check)
        passed = score >= 7 and not any(c.get("passed") is False for c in checks)
    return {
        "passed": passed,
        "score": score,
        "checks": checks,
        "issues": as_string_list(qa.get("issues")),
        "suggestions": as_string_list(qa.get("suggestions")),
        "note": _clean(qa.get("note")) if qa.get("note") else "",
    }


def normalize_editor_output(editor, chunks):
    """Validate the editor pass output against the actual chunk count.

    Discards corrections with out-of-range indices instead of letting them
    silently no-op downstream. Returns a dict that _editor_pass can consume
    directly.
    """
    if not isinstance(editor, dict):
        editor = {}
    n = len(chunks)
    corrections = []
    for c in editor.get("corrections") or []:
        if not isinstance(c, dict):
            continue
        try:
            idx = int(c.get("index", -1))
        except (TypeError, ValueError):
            continue
        if 0 <= idx < n:
            corrections.append({**c, "index": idx})
    editor = dict(editor)
    editor["corrections"] = corrections
    editor["editor_notes"] = as_string_list(editor.get("editor_notes"))[:5]
    return editor