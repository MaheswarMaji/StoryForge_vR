"""Multi-shot scenes (roadmap #2, after OpenArt's Smart Shot): one narrated scene becomes 2-3 consecutive SHOTS with
different framing and camera — an establishing wide shot, then a close-up or low angle on the main figure — cut on
sentence boundaries of the narration. Every shot is an ordinary chunk (still, character QC, clip, captions all work
unchanged); `group` ties the shots of one scene together for the editor.

Plan sources, in order: shots the script writer gave the chunk ("shots": [{shot, camera, focus}]), else the Smart Shot
planner below. Render option "multishot": off | key (hook/twist/climax/action scenes) | all.
"""
import re

from services import shots as shotlib

KEY_BEATS = {"hook", "twist", "climax", "action"}
MIN_WORDS = 14          # a scene needs enough narration to carry more than one shot (~2.5 s per shot)
MAX_SHOTS = 3


MIN_SHOT_WORDS = 5     # ~2 s of narration; a shorter shot reads as a glitch, not a cut


def split_voiceover(text: str, parts: int) -> list:
    """Split narration into `parts` contiguous pieces on SENTENCE boundaries only, balanced by words; [text] when no
    split leaves every piece at least MIN_SHOT_WORDS long. Never at a comma/clause (2026-11-11): each shot is voiced
    separately, so a clause cut was heard as a broken sentence, and the final gate then blocked the video for
    "unfinished sentences" after ~11 h of rendering (Chand Sadagar, Indra, Adhika; 21 of 31 ready scripts affected)."""
    text = " ".join(str(text or "").split())
    units = [u for u in re.split(r"(?<=[.!?।॥])\s+", text) if u]
    if len(units) >= parts:
        out = _group(units, parts)
        if len(out) == parts and min(len(o.split()) for o in out) >= MIN_SHOT_WORDS:
            return out
    return [text]


CLAUSE_END = ",;:—–-"


def rejoin_fragments(chunks: list) -> int:
    """Merge a shot whose narration stops mid-sentence back into the next shot of the SAME scene (group), in place.
    Self-healing for scripts split before split_voiceover became sentence-only. The merged shot keeps the first shot's
    picture and framing. Returns the number of merges."""
    import difflib
    merged = 0
    i = 0
    while i < len(chunks) - 1:
        a, b = chunks[i], chunks[i + 1]
        va = str((a or {}).get("voiceover") or "").strip()
        vb = str((b or {}).get("voiceover") or "").strip() if isinstance(b, dict) else ""
        if isinstance(a, dict) and isinstance(b, dict) and va and va[-1] in CLAUSE_END:
            same_scene = a.get("group") is not None and a.get("group") == b.get("group")
            # the writer itself sometimes carries a sentence into the next scene (Agastya 47→48): join those too while
            # the result stays one speakable scene and the next scene is not the closing lesson
            next_scene = (len(f"{va} {vb}".split()) <= 50 and (b.get("beat") or "").lower() != "lesson")
            if same_scene or next_scene:
                a["voiceover"] = f"{va} {vb}".strip()
                del chunks[i + 1]
                merged += 1
                continue  # the merged shot may still end mid-sentence: look at it again
        i += 1
    # a line narrated twice (the writer's near-repeat, exposed by a join) is dropped — the same rule as the script
    # gate's duplicate check (tasks._script_quality_issues: >0.8 similar to ANY earlier line), so a repaired script
    # can never fail it
    seen, i = [], 0
    while i < len(chunks):
        ch = chunks[i]
        key = " ".join(str((ch or {}).get("voiceover") or "").split()).lower() if isinstance(ch, dict) else ""
        if key and any(k == key or difflib.SequenceMatcher(None, k, key).ratio() > 0.8 for k in seen):
            del chunks[i]
            merged += 1
            continue
        if key:
            seen.append(key)
        i += 1
    groups = {}
    for ch in chunks:
        if isinstance(ch, dict) and ch.get("group") is not None:
            groups.setdefault(ch["group"], []).append(ch)
    for shots in groups.values():  # renumber; a scene left with one shot is an ordinary scene again
        for n, ch in enumerate(shots):
            if len(shots) == 1:
                for k in ("group", "shot_index", "shots_in_group"):
                    ch.pop(k, None)
            else:
                ch["shot_index"], ch["shots_in_group"] = n, len(shots)
    return merged


def _group(units: list, parts: int) -> list:
    total = sum(len(u.split()) for u in units)
    out, cur, acc = [], [], 0
    for k, u in enumerate(units):
        cur.append(u)
        acc += len(u.split())
        left_units, left_parts = len(units) - k - 1, parts - len(out) - 1
        if left_parts and (acc >= total * (len(out) + 1) / parts or left_units == left_parts):
            out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def smart_plan(chunk: dict, characters: dict) -> list:
    """Default coverage for a key scene: establish, then go close on the first visible character (low angle on the
    climax/action beat, close-up on emotion otherwise)."""
    cast = [c for c in chunk.get("cast") or [] if c in characters]
    beat = (chunk.get("beat") or "").lower()
    lead = characters.get(cast[0], {}).get("name") if cast else ""
    second = "low_angle" if beat in ("climax", "action") else "close"
    focus = (f"{lead}'s face and {chunk.get('emotion') or 'intense'} expression" if lead and second == "close"
             else f"{lead} in the moment of action" if lead else "the key detail of the action")  # no pose words
    return [{"shot": chunk.get("shot") if chunk.get("shot") in ("wide", "full") else "wide", "camera": "zoom_in",
             "focus": "the whole scene and its setting"},
            {"shot": second, "camera": "static" if second == "close" else "zoom_in", "focus": focus}]


def _wants(chunk: dict, mode: str) -> bool:
    if len(str(chunk.get("voiceover") or "").split()) < MIN_WORDS or chunk.get("group") is not None:
        return False
    if isinstance(chunk.get("shots"), list) and len(chunk["shots"]) >= 2:
        return True
    return mode == "all" or (mode == "key" and (chunk.get("beat") or "").lower() in KEY_BEATS)


def expand(chunks: list, characters: list, mode: str = "key", only: set = None) -> tuple:
    """Return (new_chunks, mapping) — mapping[i] = list of new indices for old chunk i."""
    chars = {c.get("id"): c for c in characters or [] if isinstance(c, dict)}
    out, mapping = [], {}
    for i, ch in enumerate(chunks):
        planned = None
        if only is not None:  # the owner picked these scenes: split them whatever their beat
            pick = i in only and ch.get("group") is None and len(str(ch.get("voiceover") or "").split()) >= MIN_WORDS // 2
        else:
            pick = _wants(ch, mode)
        if pick:
            planned = ch.get("shots") if isinstance(ch.get("shots"), list) and len(ch["shots"]) >= 2 else smart_plan(ch, chars)
            planned = [p for p in planned if isinstance(p, dict)][:MAX_SHOTS]
        pieces = split_voiceover(ch.get("voiceover", ""), len(planned)) if planned and len(planned) >= 2 else [None]
        if len(pieces) < 2:
            mapping[i] = [len(out)]
            out.append({k: v for k, v in ch.items() if k != "shots"})
            continue
        base_prompt = str(ch.get("video_prompt") or ch.get("visual") or "")
        mapping[i] = []
        for n, (plan, vo) in enumerate(zip(planned, pieces)):
            sub = {k: v for k, v in ch.items() if k not in ("shots", "chunk_id")}
            shot = plan.get("shot") if plan.get("shot") in shotlib.SHOTS else ("wide" if n == 0 else "close")
            sub.update(voiceover=vo, shot=shot, camera=plan.get("camera") if plan.get("camera") in shotlib.CAMERAS else "zoom_in",
                       group=i, shot_index=n, shots_in_group=len(pieces))
            focus = str(plan.get("focus") or "").strip()
            if focus:
                sub["video_prompt"] = f"{base_prompt} Framing: {shotlib.SHOTS[shot].lower()}, focused on {focus}."
                sub["visual"] = f"{ch.get('visual', '')} — {focus}"[:300]
            if plan.get("cast") and isinstance(plan["cast"], list):
                sub["cast"] = [c for c in plan["cast"] if c in (ch.get("cast") or [])]
            if n > 0:
                sub.pop("hook_card", None)
            mapping[i].append(len(out))
            out.append(sub)
    return out, mapping


def renumber_media(story_id: str, mapping: dict):
    """Move per-scene media of unsplit scenes to their new index (highest first, so nothing is overwritten) and drop the
    media of split scenes (their shots render fresh)."""
    from services.ocr import MEDIA_ROOT
    dirs = [("audio", "mp3"), ("frames", "png"), ("clips", "mp4")]
    for old in sorted(mapping, reverse=True):
        new = mapping[old]
        for sub, ext in dirs:
            src = MEDIA_ROOT / sub / story_id / f"{old:02d}.{ext}"
            side = list(src.parent.glob(f"{old:02d}.{ext}.*")) if src.parent.exists() else []
            if len(new) > 1:
                src.unlink(missing_ok=True)
                for f in side:
                    f.unlink(missing_ok=True)
            elif new[0] != old and src.exists():
                src.rename(src.with_name(f"{new[0]:02d}.{ext}"))
                for f in side:
                    f.rename(f.with_name(f.name.replace(f"{old:02d}.{ext}", f"{new[0]:02d}.{ext}", 1)))
