"""Per-account character library (roadmap #1, after OpenArt's Character Builder).

A library character is approved once — name, aliases, visual bible text, a reference portrait — and reused in every
story: the cast planner's characters are matched to it by name/alias, their bible text replaced by the library's, and
the portrait handed to the studio stills batch as the character's reference (character_reference_paths), so Shiva or
Ganesha look the same in every story and episode, and character repairs always have a portrait.

Storage: db.characters {_id, owner_id, name, aliases, description, head_type, portrait, created_at, updated_at, source};
portraits under STORAGE_ROOT/characters/<owner>/<id>.png (an allowed studio reference root).
"""
import re
import uuid
from pathlib import Path

from db import db
from models import utcnow


def _dir(owner_id: str) -> Path:
    from services.storage import STORAGE_ROOT
    d = STORAGE_ROOT / "characters" / re.sub(r"[^A-Za-z0-9_-]+", "_", owner_id or "shared")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _norm(s: str) -> str:
    s = re.sub(r"^(lord|goddess|god|sage|rishi|king|queen|prince|princess|shri|sri)\s+", "", str(s or "").strip().lower())
    return re.sub(r"[^a-z0-9ऀ-෿]+", "", s)


def keys(c: dict) -> set:
    return {k for k in {_norm(c.get("name")), _norm(c.get("id")), *(_norm(a) for a in c.get("aliases") or [])} if k}


def out(c: dict) -> dict:
    from services import vision_qc
    return {"id": c["_id"], "name": c.get("name", ""), "aliases": c.get("aliases") or [], "description": c.get("description", ""),
            "head_type": vision_qc.character_head(c), "has_portrait": bool(c.get("portrait") and Path(c["portrait"]).exists()),
            "portrait_url": f"/api/characters/{c['_id']}/portrait" if c.get("portrait") else None,
            "portrait_status": c.get("portrait_status") or ("ready" if c.get("portrait") else ""),
            "portrait_error": c.get("portrait_error", ""), "source": c.get("source", ""), "updated_at": c.get("updated_at")}


async def list_for(owner_id: str) -> list:
    return [c async for c in db.characters.find({"owner_id": owner_id}).sort("name", 1)]


async def create(owner_id: str, name: str, description: str, aliases=None, source: str = "") -> dict:
    doc = {"_id": uuid.uuid4().hex[:16], "owner_id": owner_id, "name": name.strip()[:80],
           "aliases": [a.strip()[:60] for a in (aliases or []) if a.strip()][:8], "description": description.strip()[:1400],
           "portrait": "", "source": source, "created_at": utcnow(), "updated_at": utcnow()}
    await db.characters.insert_one(doc)
    return doc


def save_portrait(c: dict, src: Path) -> str:
    dest = _dir(c["owner_id"]) / f"{c['_id']}.png"
    from PIL import Image
    with Image.open(src) as im:
        im.convert("RGB").save(dest)
    return str(dest)


async def set_portrait(c: dict, src: Path):
    path = save_portrait(c, src)
    await db.characters.update_one({"_id": c["_id"]}, {"$set": {"portrait": path, "updated_at": utcnow()}})
    return path


async def match_story(story: dict) -> dict:
    """Swap the story's characters for the owner's library entries with the same name/alias. Returns
    {"characters": [...], "refs": {story_char_id: portrait}, "matched": [names]}; story characters keep their ids so
    every scene's cast stays valid."""
    owner = story.get("owner_id") or ""
    lib = await list_for(owner) if owner else []
    chars = [dict(c) for c in story.get("characters") or [] if isinstance(c, dict)]
    refs, matched = {}, []
    for c in chars:
        hit = next((l for l in lib if keys(l) & keys(c)), None)
        if not hit:
            continue
        c["description"] = hit.get("description") or c.get("description", "")
        c["library_id"] = hit["_id"]
        matched.append(hit.get("name"))
        if hit.get("portrait") and Path(hit["portrait"]).exists() and c.get("id"):
            refs[c["id"]] = hit["portrait"]
    return {"characters": chars, "refs": refs, "matched": matched}


async def apply_to_story(story_id: str) -> list:
    """Match + persist: characters (library bible text) and the matched portraits (story.library_refs)."""
    story = await db.stories.find_one({"_id": story_id})
    if not story:
        return []
    m = await match_story(story)
    if not m["matched"]:
        return []
    # portraits live on the story (studio_local merges them into the batch references) — not in story_engines, whose
    # PUT replaces the whole document
    await db.stories.update_one({"_id": story_id}, {"$set": {"characters": m["characters"], "library_refs": m["refs"]}})
    return m["matched"]


async def save_from_story(owner_id: str, story: dict, char_id: str) -> dict:
    """Add a story's character (bible text + its studio portrait) to the owner's library."""
    from services import studio_repair
    c = next((x for x in story.get("characters") or [] if x.get("id") == char_id), None)
    if not c:
        raise ValueError("character not in this story")
    existing = next((l for l in await list_for(owner_id) if keys(l) & keys(c)), None)
    doc = existing or await create(owner_id, c.get("name") or char_id, c.get("description", ""),
                                   aliases=[char_id], source=f"story {story['_id']}")
    portrait = studio_repair.portrait(story["_id"], char_id, story)
    if portrait:
        await set_portrait(doc, portrait)
    return await db.characters.find_one({"_id": doc["_id"]})


async def delete(c: dict):
    if c.get("portrait"):
        Path(c["portrait"]).unlink(missing_ok=True)
    await db.characters.delete_one({"_id": c["_id"]})


PORTRAIT_STYLE = "Indian miniature painting style, rich colours, clean linework"


async def generate_portrait(char_id: str, style: str = "", seed: int = 0, note=None) -> str:
    """Render a reference portrait on the studio GPU (repair tool, scene mode with no references): one full-figure,
    front-facing character on a plain background — the image the stills batch will use as this character's reference."""
    from services import studio_repair
    c = await db.characters.find_one({"_id": char_id})
    if not c:
        raise ValueError("character not found")
    prompt = (f"{(style or PORTRAIT_STYLE).strip()}. Character reference sheet portrait of {c['name']}: {c['description']} "
              f"Exactly one figure, standing, full body, facing the viewer, whole head and feet visible, plain light "
              f"neutral background, no other people, no text.")
    img = await studio_repair.scene(f"lib_{char_id}", 0, [], prompt, seed or int(uuid.uuid4().int % 10**6), note=note)
    path = await set_portrait(c, img)
    await db.characters.update_one({"_id": char_id}, {"$set": {"portrait_status": "ready"}})
    return path
