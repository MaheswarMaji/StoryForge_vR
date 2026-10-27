"""Per-account character library (roadmap #1, after OpenArt's Character Builder).

A library character is approved once — name, aliases, visual bible text, a reference portrait — and reused in every
story: the cast planner's characters are matched to it by name/alias, their bible text replaced by the library's, and
the portrait handed to the studio stills batch as the character's reference (character_reference_paths), so Shiva or
Ganesha look the same in every story and episode, and character repairs always have a portrait.

Storage: db.characters {_id, owner_id, name, aliases, description, head_type, portrait, portraits {style: path},
created_at, updated_at, source}; portraits under STORAGE_ROOT/characters/<owner>/ (an allowed studio reference root).

Two-way (owner request 2026-10-20): owner_id "standard" holds the shared STANDARD characters (services/character_catalog:
archetypes, deities, epic figures; portraits in every art style rendered on the idle GPU). A story character matches the
owner's own library first, then the standard one. A story character that matches nothing is added to the owner's library
(demand) and gets its approved portrait from that video (harvest, services/asset_needs).
"""
import re
import uuid
from pathlib import Path

from db import db
from models import utcnow


STANDARD_OWNER = "standard"


def _dir(owner_id: str) -> Path:
    from services.storage import STORAGE_ROOT
    d = STORAGE_ROOT / "characters" / re.sub(r"[^A-Za-z0-9_-]+", "_", owner_id or "shared")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _norm(s: str) -> str:
    s = re.sub(r"^(lord|goddess|god|sage|rishi|king|queen|prince|princess|shri|sri)\s+", "", str(s or "").strip().lower())
    return re.sub(r"[^a-z0-9ऀ-෿]+", "", s)


TITLES = (r"lord|goddess|god|sage|rishi|maharishi|maharshi|devarshi|devrishi|brahmarshi|rajarshi|muni|mahamuni|shri|sri|"
          r"shree|bhagwan|bhagavan|swami|acharya|guru|king|raja|maharaja|emperor|samrat|queen|rani|maharani|prince|"
          r"rajkumar|princess|rajkumari|devi|mata|the")


def canon(s: str) -> str:
    """Spelling- and title-insensitive key (2026-10-26: "Narada Muni" in Chitraketu's script missed the library's
    "Narada"/"Narad Muni" and a duplicate Narada was drawn): titles anywhere are dropped, then Hindi transliteration
    variants fold together — sh/s, w/v, ph/f, doubled vowels, and the final schwa (Narada = Narad, Rama = Ram)."""
    t = re.sub(r"\(([^)]*)\)", r" \1 ", str(s or "").lower())
    words = [w for w in re.split(r"[^a-z0-9]+", t) if w and not re.fullmatch(TITLES, w)]
    if not words:
        return ""
    w = "".join(words)
    for a, b in (("sh", "s"), ("w", "v"), ("ph", "f"), ("aa", "a"), ("ee", "i"), ("oo", "u"), ("ii", "i"), ("uu", "u")):
        w = w.replace(a, b)
    w = re.sub(r"(.)\1+", r"\1", w)
    return "~" + (w[:-1] if len(w) > 3 and w.endswith("a") else w)


def keys(c: dict) -> set:
    """Exact keys for the name, id and every alias; spelling/title-insensitive keys for the NAME and id only — an
    epithet alias must match exactly ("Dhananjay" in a Mughal-era story is not Arjuna)."""
    main = [c.get("name"), c.get("id")]
    main += [m for n in list(main) for m in re.findall(r"\(([^)]+)\)", str(n or ""))]  # "Divine Being (Vishnu)"
    main += [re.sub(r"\s*\([^)]*\)", "", str(n or "")) for n in list(main) if "(" in str(n or "")]  # "Indra (Disguised)"
    names = main + list(c.get("aliases") or [])
    return {k for k in {*(_norm(n) for n in names), *(canon(n) for n in main)} if k and k != "~"}


def portrait_for(c: dict, style: str = ""):
    """Best portrait path for a style: that style's portrait, else the main one, else any style's."""
    ps = c.get("portraits") or {}
    for p in (ps.get(style or ""), c.get("portrait"), *ps.values()):
        if p and Path(p).is_file():
            return p
    return None


def out(c: dict, style: str = "") -> dict:
    from services import vision_qc
    p = portrait_for(c, style)
    return {"id": c["_id"], "name": c.get("name", ""), "aliases": c.get("aliases") or [], "description": c.get("description", ""),
            "head_type": vision_qc.character_head(c), "has_portrait": bool(p),
            "portrait_url": f"/api/characters/{c['_id']}/portrait" + (f"?style={style}" if style else "") if p else None,
            "standard": c.get("owner_id") == STANDARD_OWNER, "kind": c.get("kind", ""),
            "styles": sorted(k for k, v in (c.get("portraits") or {}).items() if v and Path(v).is_file()),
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


async def seed_standard() -> int:
    """Insert/refresh the shared standard characters (descriptions are only set on insert, so admin edits survive)."""
    from services.character_catalog import STANDARD
    n = 0
    for cid, name, aliases, kind, desc in STANDARD:
        r = await db.characters.update_one({"_id": f"std_{cid}"}, {
            "$setOnInsert": {"owner_id": STANDARD_OWNER, "name": name, "description": desc, "portrait": "", "portraits": {},
                             "source": "standard catalog", "created_at": utcnow()},
            "$set": {"aliases": aliases, "kind": kind, "updated_at": utcnow()}}, upsert=True)
        n += bool(r.upserted_id)
    return n


async def match_story(story: dict) -> dict:
    """Swap the story's characters for library entries with the same name/alias — the owner's own library first, then
    the shared standard characters. Returns {"characters", "refs": {story_char_id: portrait}, "matched", "unmatched"};
    story characters keep their ids so every scene's cast stays valid."""
    owner = story.get("owner_id") or ""
    style = (story.get("render") or {}).get("art_style") or ""
    lib = (await list_for(owner) if owner else []) + await list_for(STANDARD_OWNER)
    chars = [dict(c) for c in story.get("characters") or [] if isinstance(c, dict)]
    refs, matched, unmatched = {}, [], []
    lib = [l for l in lib if not l.get("duplicate_of")]
    for c in chars:
        exact = {k for k in keys(c) if not k.startswith("~")}
        hit = next((l for l in lib if keys(l) & exact), None) or next((l for l in lib if keys(l) & keys(c)), None)
        if not hit:
            unmatched.append(c)
            continue
        c["description"] = hit.get("description") or c.get("description", "")
        c["library_id"] = hit["_id"]
        matched.append(hit.get("name"))
        p = portrait_for(hit, style)
        if p and c.get("id"):
            refs[c["id"]] = p
    return {"characters": chars, "refs": refs, "matched": matched, "unmatched": unmatched}


async def apply_to_story(story_id: str) -> list:
    """Match + persist: characters (library bible text) and the matched portraits (story.library_refs)."""
    story = await db.stories.find_one({"_id": story_id})
    if not story:
        return []
    m = await match_story(story)
    owner = story.get("owner_id") or ""
    if owner:  # demand: characters the library does not know join the owner's library (portrait from this video later)
        for c in m["unmatched"]:
            if not (c.get("name") and c.get("description")):
                continue
            doc = await create(owner, c["name"], c["description"], aliases=[c.get("id") or ""], source=f"story {story_id}")
            await db.characters.update_one({"_id": doc["_id"]}, {"$set": {"portraits": {}, "demand": True}})
            c["library_id"] = doc["_id"]
            m["matched"].append(doc["name"])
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
