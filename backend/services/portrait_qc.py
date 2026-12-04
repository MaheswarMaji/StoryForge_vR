"""Portrait check before any scene uses a portrait (owner 2026-10-28; women were drawn with beards on 2026-10-27 and
nothing looked: Sharmishta, Kamala, Chitrangada).

The local vision model answers one literal question per woman's portrait: is there any beard, moustache or stubble.
Measured on the real portraits (2026-10-28): qwen3-vl 8B flagged all 3 bearded women and passed all 5 correct ones;
insightface's gender estimate missed one bearded woman (called her female), so it is only the fallback when the vision
model is unavailable. Results are cached by file + mtime (a portrait is checked once).
"""
import asyncio
import json
import os
from pathlib import Path

VERSION = "p1"
CACHE = Path(os.environ.get("PORTRAIT_QC_CACHE", "/home/siddhesh/apps/storyforge/storage/characters/.portrait_qc.json"))
SCHEMA = {"type": "object", "required": ["facial_hair", "looks_like"], "properties": {
    "facial_hair": {"type": "boolean"}, "looks_like": {"type": "string", "enum": ["man", "woman", "unclear"]}}}
SYSTEM = "You describe images literally. You never guess who a person is."
PROMPT = ("Look closely at the face of the main person in this picture. facial_hair: is there ANY beard, moustache, "
          "goatee or stubble on the face (true/false)? looks_like: does the person look like a man or a woman?")


def _key(p: Path) -> str:
    return f"{VERSION}|{p.resolve()}|{p.stat().st_mtime:.0f}"


def _load() -> dict:
    try:
        return json.loads(CACHE.read_text()) if CACHE.exists() else {}
    except Exception:
        return {}


async def _woman_ok(path: Path, child=False) -> dict:
    """{"ok", "why", "by"} for a woman's portrait."""
    from services import vision_qc
    try:
        r = await vision_qc._ask([path], SYSTEM, PROMPT, SCHEMA, max_tokens=120)
        if child and type(r.get("facial_hair")) is not bool:
            raise ValueError("missing facial hair verdict")
        if r.get("facial_hair"):
            if child:
                return {"ok": False, "why": "child portrait has facial hair", "by": "vision"}
            return {"ok": False, "why": "a woman drawn with a beard or moustache", "by": "vision"}
        return {"ok": True, "why": "", "by": "vision"}
    except Exception as e:  # vision model unavailable: insightface's gender estimate as the fallback
        if child:
            return {"ok": False, "why": "child facial hair check unavailable", "by": "unchecked"}
        from services import face_id
        try:
            g = await asyncio.to_thread(face_id.gender_age, path)
        except Exception:
            g = None
        if g and g.get("gender") == "M":
            return {"ok": False, "why": "a woman's portrait that reads as a man (face model)", "by": "face"}
        return {"ok": True, "why": "", "by": f"unchecked ({str(e)[:80]})"}


async def problems(story: dict, chunks: list, drop: bool = False) -> list:
    """Problems with the portraits of the characters the scenes use. drop=True also removes a failed portrait from
    the story's references, so the cast builder draws that character again."""
    from services import cast_design, life_stages
    used = {cid for ch in chunks if isinstance(ch, dict) for cid in (ch.get("cast") or [])}
    refs = story.get("library_refs") or {}
    cache, out, dropped = _load(), [], []
    for c in story.get("characters") or []:
        cid = c.get("id") if isinstance(c, dict) else None
        p = Path(refs.get(cid) or "") if cid else None
        if cid not in used or not p or not p.is_file() or not cast_design._human(c):
            continue
        age = cast_design.age(c)
        child = (age if age is not None else life_stages.implied_age(c)) < 13
        if not child and cast_design.gender(c) != "f":
            continue
        k = _key(p) + ("-child" if child else "")
        if k not in cache:
            cache[k] = await _woman_ok(p, child=True) if child else await _woman_ok(p)
            try:
                CACHE.write_text(json.dumps({k: v for k, v in cache.items() if v.get("by") != "unchecked"}))
            except OSError:
                pass
        r = cache[k]
        if not r.get("ok"):
            out.append(f"portrait of {c.get('name') or cid}: {r.get('why')}")
            if drop and r.get("by") != "unchecked":
                refs.pop(cid, None)
                dropped.append(cid)
    if dropped:
        from db import db
        story["library_refs"] = refs
        await db.stories.update_one({"_id": story["_id"]}, {"$unset": {f"library_refs.{cid}": "" for cid in dropped}})
        print(f"[portrait_qc] {story['_id']}: portraits rejected and dropped for a redraw: {dropped}", flush=True)
    return out
