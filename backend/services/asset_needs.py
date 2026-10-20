"""Two-way asset library (owner request 2026-10-20): every video DRAWS from the library and FEEDS it.

  supply  — before stills: one fast LLM call lists the story's locations and elements and maps each to an existing
            library subject (or "new"). Establishing scenes (only the place, no characters, no specific event) whose
            location exists in the story's art style get the library plate as their still — no GPU, and the same place
            looks the same in every video.
  demand  — locations/elements the library lacks become new subjects (db.asset_subjects); the idle generator renders
            them FIRST (story's style first) so the next video that needs them finds them.
  harvest — after a successful render: QC-passed scene stills and the cast's portraits are added to the library
            (portraits get transparent cut-outs in the asset tick), so everything a video creates is reusable.
"""
import json
import re
import shutil
from pathlib import Path

from db import db
from models import utcnow
from services import asset_catalog as C
from services import assets
from services.llm import ask_json
from services.ocr import MEDIA_ROOT

SYSTEM = ("You are an animation art director who plans reusable 2D assets for a video. You respond with valid JSON only.")
ELEMENT_CATS = [c for c, (k, _) in C.CATALOG.items() if k == "element"]


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:40] or "item"


async def library_subjects() -> list:
    """Static catalog + dynamic subjects: [{slug, category, kind, subject}]."""
    out = [{"slug": s, "category": c, "kind": k, "subject": t} for c, (k, subs) in C.CATALOG.items() for s, t in subs]
    async for d in db.asset_subjects.find({}):
        out.append({"slug": d["slug"], "category": d["category"], "kind": d["kind"], "subject": d["subject"]})
    return out


STOP = set("a an the and with of in on at by to from for its his her their this that is are was were one two very "
           "scene shot image picture wide medium close view showing shows stands standing near into over under "
           "ancient indian large small big old young".split())


WORN = re.compile(r"\b(turban|crown|jewel|ornament|necklace|bracelet|earring|robe|dhoti|sari|garment|cloth(es|ing)?|"
                  r"staff|garland|armou?r|tilak|beard|hair|carried by|worn by|wears|in (his|her) hand)\b", re.I)


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z]{3,}", (text or "").lower()) if w not in STOP}


def match(lib: list, kind: str, name: str, description: str):
    """Deterministic library match: keyword overlap of name+description with a subject's slug+text. 'category/slug' or ''."""
    want = _words(f"{name} {name} {description}")  # the name counts double
    best, score = "", 0.0
    for x in lib:
        if x["kind"] != kind:
            continue
        have = _words(f"{x['slug'].replace('_', ' ')} {x['subject']}")
        common = want & have
        sc = len(common) / max(4, len(want))
        nw = _words(name)
        short = bool(nw) and len(nw) <= 3 and (nw <= set(x["slug"].split("_")) or nw <= have)  # "Peacock", "Mount Kailash"
        if (len(common) >= 2 or short) and max(sc, 0.5 if short else 0) > score:
            best, score = f"{x['category']}/{x['slug']}", max(sc, 0.5 if short else 0)
    return best if score >= 0.3 else ""


async def plan_needs(story: dict) -> dict:
    """LLM lists what the SCENES need (it never sees the library, so it cannot parrot it); matching is deterministic."""
    chunks = (story.get("script") or {}).get("chunks") or []
    scenes = [{"index": i, "has_characters": bool(c.get("cast")),
               "visual": str(c.get("video_prompt") or c.get("visual") or "")[:350]} for i, c in enumerate(chunks)]
    prompt = f"""Scenes of one video:
{json.dumps(scenes, ensure_ascii=False)}

1. LOCATIONS the scenes actually take place in (max 5): "name", "description" (the place only, no people, one
   sentence), "scenes" (indices that take place there), "establishing" (indices of scenes WITHOUT characters whose
   picture is only this place, with no specific event).
2. Background ELEMENTS the scenes explicitly show besides the main characters (animals, vehicles, extras, trees,
   props; max 6; only things written in the scene text). NEVER anything a character wears or holds (clothes, turban,
   crown, jewellery, ornaments, staff, weapons in hand) — those belong to the character, not the library: "name", "category" (one of {", ".join(ELEMENT_CATS)}),
   "description" (one subject, one sentence), "scenes".
Return ONLY JSON: {{"locations": [...], "elements": [...]}}"""
    data = await ask_json(SYSTEM, prompt, session="asset-needs", fast=True)
    lib = await library_subjects()
    text = " ".join(s["visual"].lower() for s in scenes)
    out = {"locations": [], "elements": []}
    chars = set()
    for c in story.get("characters") or []:
        chars |= _words(f"{c.get('name', '')} {c.get('id', '')}")
    for r in data.get("locations") or []:
        if not isinstance(r, dict) or not r.get("name") or re.search(r"unknown|unspecified|n/?a", r["name"], re.I):
            continue
        r["scenes"] = [i for i in r.get("scenes") or [] if isinstance(i, int) and 0 <= i < len(chunks)]
        if not r["scenes"]:
            continue  # a location no scene uses is not a need
        r["establishing"] = [i for i in r.get("establishing") or [] if i in r["scenes"] and not chunks[i].get("cast")]
        r["library"] = match(lib, "background", r["name"], r.get("description", ""))
        out["locations"].append(r)
    for r in data.get("elements") or []:
        if not isinstance(r, dict) or not r.get("name"):
            continue
        if not (_words(r["name"]) & _words(text)):
            continue  # not written in any scene: the model invented it
        if WORN.search(f"{r['name']} {r.get('description', '')}"):
            continue  # costume / held item: part of the character
        if _words(r["name"]) & chars or any(len(_words(r["name"]) & _words(l["name"])) >= min(2, len(_words(l["name"])))
                                            for l in out["locations"]):
            continue  # a main character or a location, not a background element
        r["library"] = match(lib, "element", r["name"], r.get("description", ""))
        out["elements"].append(r)
    merged = {}
    for r in out["locations"]:
        m = merged.setdefault(r["name"].lower(), r)
        if m is not r:
            m["scenes"] = sorted(set(m["scenes"]) | set(r["scenes"]))
            m["establishing"] = sorted(set(m["establishing"]) | set(r["establishing"]))
    out["locations"], out["elements"] = list(merged.values())[:5], out["elements"][:6]
    return out


async def _register(kind: str, category: str, name: str, description: str, story: dict) -> str:
    """A new library subject born from a video's need. Returns 'category/slug'."""
    slug = _slug(name)
    if category not in C.CATALOG and kind == "background":
        category = "story_locations"
    sid = f"{category}/{slug}"
    style = (story.get("render") or {}).get("art_style") or "painterly_cinematic"
    await db.asset_subjects.update_one({"_id": sid}, {
        "$setOnInsert": {"slug": slug, "category": category, "kind": kind, "subject": description.strip()[:300],
                         "created_at": utcnow(), "source_story": story["_id"]},
        "$addToSet": {"styles": style, "stories": story["_id"]}, "$set": {"last_needed_at": utcnow()}}, upsert=True)
    return sid


async def prepare(story: dict, chunks: list) -> dict:
    """Plan → register demand → supply establishing plates. Never fails the render (returns {} on error)."""
    sid = story["_id"]
    style = (story.get("render") or {}).get("art_style") or "painterly_cinematic"
    try:
        needs = await plan_needs(story)
    except Exception as e:
        print(f"[assets] needs planning unavailable: {str(e)[:160]}", flush=True)
        return {}
    supplied, demanded = [], []
    for loc in needs["locations"]:
        ref = loc["library"] or await _register("background", "story_locations", loc["name"], loc.get("description") or loc["name"], story)
        loc["asset_subject"] = ref
        if not loc["library"]:
            demanded.append(ref)
        cat, slug = ref.split("/", 1)
        doc = await db.assets.find_one({"style": style, "category": cat, "slug": slug}, sort=[("variant", 1)])
        for i in loc.get("establishing") or []:
            if not isinstance(i, int) or not 0 <= i < len(chunks) or chunks[i].get("cast"):
                continue  # only character-free establishing shots take a library plate
            frame = MEDIA_ROOT / "frames" / sid / f"{i:02d}.png"
            if doc and Path(doc["path"]).is_file() and not frame.exists():
                frame.parent.mkdir(parents=True, exist_ok=True)
                from PIL import Image
                with Image.open(doc["path"]) as im:
                    im.convert("RGB").save(frame)
                supplied.append({"scene": i, "asset": doc["_id"]})
    for el in needs["elements"]:
        ref = el["library"] or await _register("element", el.get("category") if el.get("category") in ELEMENT_CATS else "props",
                                               el["name"], el.get("description") or el["name"], story)
        el["asset_subject"] = ref
        if not el["library"]:
            demanded.append(ref)
    summary = {"locations": needs["locations"], "elements": needs["elements"], "supplied": supplied, "demanded": demanded}
    await db.stories.update_one({"_id": sid}, {"$set": {"asset_needs": summary}})
    if supplied or demanded:
        print(f"[assets] story {sid}: {len(supplied)} scene(s) from the library, {len(demanded)} new subject(s) queued", flush=True)
    return summary


async def harvest(story_id: str) -> int:
    """After a successful render: QC-passed stills + cast portraits into the library."""
    from services import studio_repair
    story = await db.stories.find_one({"_id": story_id})
    if not story:
        return 0
    style = (story.get("render") or {}).get("art_style") or "channel"
    qc = (story.get("media") or {}).get("frame_qc") or {}
    chunks = (story.get("script") or {}).get("chunks") or []
    names = {c.get("id"): c.get("name") for c in story.get("characters") or []}
    supplied = {s["scene"] for s in (story.get("asset_needs") or {}).get("supplied") or []}
    n = 0
    dst_dir = assets.asset_dir() / style
    for i, ch in enumerate(chunks):
        frame = MEDIA_ROOT / "frames" / story_id / f"{i:02d}.png"
        if not frame.is_file() or i in supplied or not (qc.get(str(i)) or {}).get("ok", True):
            continue
        dst = dst_dir / "story_scenes" / f"{story_id}_{i:02d}.png"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(frame, dst)
        cast = [names.get(c, c) for c in ch.get("cast") or []]
        await db.assets.replace_one({"_id": f"{style}/story_scenes/{story_id}_{i:02d}"}, {
            "style": style, "category": "story_scenes", "slug": f"{story_id}_{i:02d}", "kind": "scene", "variant": 1,
            "subject": str(ch.get("visual") or ch.get("video_prompt") or "")[:300], "cast": cast, "source_story": story_id,
            "path": str(dst), "created_at": utcnow()}, upsert=True)
        n += 1
    for c in story.get("characters") or []:
        p = studio_repair.portrait(story_id, c.get("id"), story)
        if not p:
            continue
        lib_char = await db.characters.find_one({"_id": c.get("library_id")}) if c.get("library_id") else None
        if lib_char and style != "channel" and not (lib_char.get("portraits") or {}).get(style):
            # two-way characters: this video's approved portrait becomes the library portrait for its art style
            from services import character_library
            dest = character_library._dir(lib_char["owner_id"]) / f"{lib_char['_id']}_{style}.png"
            shutil.copyfile(p, dest)
            await db.characters.update_one({"_id": lib_char["_id"]}, {"$set": {f"portraits.{style}": str(dest),
                                                                                "updated_at": utcnow()}})
            n += 1
        if lib_char and lib_char.get("owner_id") not in ("standard",) and lib_char.get("demand"):
            continue  # an owner's private character stays out of the shared asset list
        dst = dst_dir / "story_characters" / f"{story_id}_{_slug(c.get('id') or c.get('name'))}.png"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dst)
        await db.assets.update_one({"_id": f"{style}/story_characters/{dst.stem}"}, {"$set": {
            "style": style, "category": "story_characters", "slug": dst.stem, "kind": "element", "variant": 1,
            "subject": f"{c.get('name')}: {str(c.get('description') or '')[:240]}", "source_story": story_id,
            "path": str(dst), "created_at": utcnow()}, "$setOnInsert": {"cutout": ""}}, upsert=True)
        n += 1
    print(f"[assets] harvested {n} asset(s) from story {story_id}", flush=True)
    return n
