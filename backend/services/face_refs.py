"""Reference face set: every main character gets a face of their own (owner 2026-10-26: "build the reference face set").

Why: the image model draws one default face whatever the prompt says — face traits in the text moved Yayati~Puru only
from ArcFace 0.63 to 0.55, and contrast re-renders made it worse (0.65-0.69). Selection works where prompting does not:
draw many candidate head-and-shoulder faces (varied age, skin, features, seeds), measure them with ArcFace
(services/face_id) and keep only a set that is far apart from each other (greedy farthest-point, max pairwise
SET_MAX). A new character's portrait is then drawn FROM its assigned face (repair tool "scene" mode, the face as the
reference image), so different characters start from different faces instead of the model's default.

db.face_refs: {_id, gender m/f, band young/adult/old, skin, path, prompt, assigned: [owner:character]}
"""
import hashlib
import json
import os
import random
import re
from pathlib import Path

from db import db
from models import utcnow

# Turned OFF by the owner 2026-10-27 (it drew beards on women: Sharmishta, Kamala, Chitrangada). Off: new portraits
# use the text-only portrait as before 2026-10-26 and the library redraw job refuses. FACE_REFS=1 turns it back on.
ENABLED = os.environ.get("FACE_REFS", "0") == "1"
FACE_DIR = Path(os.environ.get("FACE_REF_DIR", "/home/siddhesh/apps/storyforge/storage/characters/faces"))
SET_MAX = float(os.environ.get("FACE_SET_MAX", "0.42"))  # library distinct pairs: median 0.18, p95 0.47
PER_GROUP = int(os.environ.get("FACE_SET_PER_GROUP", "10"))
CANDIDATES = {"young": 16, "adult": 16, "old": 8}
SKINS = ["fair", "wheatish", "light brown", "medium brown", "deep brown", "dark brown"]
AGES = {"young": ("18 to 24 year old", 21), "adult": ("30 to 45 year old", 38), "old": ("65 to 80 year old", 72)}


def band_of(age) -> str:
    return "young" if age and age < 26 else "old" if age and age >= 55 else "adult"


def skin_of(text: str) -> str:
    t = (text or "").lower()
    for word, skin in (("fair", "fair"), ("golden", "fair"), ("pink", "fair"), ("wheat", "wheatish"), ("light brown", "light brown"),
                       ("tan", "medium brown"), ("bronze", "medium brown"), ("dusky", "deep brown"), ("dark", "dark brown"),
                       ("deep", "deep brown")):
        if word in t:
            return skin
    return ""


def candidates(style_text: str) -> list:
    """The candidate faces to draw: per gender and age band, varied skin and features, deterministic seeds."""
    from services import cast_design
    out = []
    for g in ("f", "m"):
        pools = cast_design.POOLS[g]
        for band, n in CANDIDATES.items():
            rnd = random.Random(f"faces:{g}:{band}")
            for k in range(n):
                skin = SKINS[k % len(SKINS)]
                feats = ", ".join(rnd.choice(pools[t]) for t in ("face", "nose", "brows", "eyes"))
                hair = ("white hair tied back" if band == "old" else "black hair tied back")
                who = f"{AGES[band][0]} Indian {'woman' if g == 'f' else 'man'}"
                if g == "m" and band == "old":
                    feats += ", white beard"
                fid = f"{g}_{band}_{k:02d}"
                out.append({"id": fid, "gender": g, "band": band, "skin": skin,
                            "width": 768, "height": 768,
                            "seed": int(hashlib.sha256(f"face:{fid}".encode()).hexdigest()[:8], 16),
                            "prompt": f"{style_text}. Close-up head-and-shoulders portrait of a {who} with {skin} skin, "
                                      f"{feats}, {hair}, calm neutral expression, looking straight at the viewer, plain soft "
                                      "grey background, no crown, no jewellery, no headwear, exactly one person, no text."})
    return out


def _select(group: list, emb: dict) -> list:
    """Greedy farthest-point: keep faces whose ArcFace similarity to every kept face stays under SET_MAX."""
    vec = {c["id"]: emb.get(c["path"]) for c in group if emb.get(c["path"])}
    if not vec:
        return []
    dot = lambda a, b: sum(x * y for x, y in zip(vec[a], vec[b]))
    ids = list(vec)
    start = min(ids, key=lambda a: sum(dot(a, b) for b in ids if b != a))  # the least "average" face first
    kept = [start]
    while len(kept) < PER_GROUP:
        rest = [a for a in ids if a not in kept]
        if not rest:
            break
        best = min(rest, key=lambda a: max(dot(a, b) for b in kept))
        if max(dot(best, b) for b in kept) > SET_MAX:
            break
        kept.append(best)
    return [c for c in group if c["id"] in kept]


async def build_set(style: str = "painterly_cinematic", note=None) -> dict:
    """Draw the candidates (one studio session), keep a mutually distinct set, store it. Idempotent per style."""
    import asyncio
    from services import assets, face_id, render_opts
    have = await db.face_refs.count_documents({"style": style})
    if have:
        return {"kept": have, "skipped": "set exists"}
    style_text = render_opts.ART_STYLES.get(style) or style
    items = candidates(style_text)
    if note:
        await note(f"Drawing {len(items)} candidate faces for the reference set")
    out = await assets.render_now(f"faces_{style}", [{k: it[k] for k in ("id", "prompt", "width", "height", "seed")}
                                                      for it in items], timeout_min=120)
    FACE_DIR.mkdir(parents=True, exist_ok=True)
    for it in items:
        if it["id"] in out:
            dst = FACE_DIR / f"{style}_{it['id']}.png"
            dst.write_bytes(Path(out[it["id"]]).read_bytes())
            it["path"] = str(dst)
    drawn = [it for it in items if it.get("path")]
    emb = await asyncio.to_thread(face_id.embeddings, [it["path"] for it in drawn])
    kept = []
    for g in ("f", "m"):
        for band in CANDIDATES:
            kept += _select([it for it in drawn if it["gender"] == g and it["band"] == band], emb)
    for it in kept:
        await db.face_refs.replace_one({"_id": f"{style}:{it['id']}"}, {
            "_id": f"{style}:{it['id']}", "style": style, "gender": it["gender"], "band": it["band"], "skin": it["skin"],
            "path": it["path"], "prompt": it["prompt"], "assigned": [], "created_at": utcnow()}, upsert=True)
    report = {"drawn": len(drawn), "kept": len(kept),
              "per_group": {f"{g}_{b}": sum(1 for k in kept if k["gender"] == g and k["band"] == b)
                            for g in ("f", "m") for b in CANDIDATES}}
    print(f"[faces] reference set {style}: {report}", flush=True)
    return report


async def pick(c: dict, style: str, avoid: list, owner_key: str) -> dict:
    """The set face for character c: same gender (and age band when possible), unused, preferring the described skin,
    and the one least like the faces in `avoid` (portrait paths already in this cast). Marks it assigned."""
    import asyncio
    from services import cast_design, face_id
    g = cast_design.gender(c)
    if not g:
        return None
    band, skin = band_of(cast_design.age(c)), skin_of(c.get("description"))
    pool = [f async for f in db.face_refs.find({"style": style, "gender": g})]
    if not pool:
        return None
    mine = [f for f in pool if owner_key in (f.get("assigned") or [])]
    if mine:
        return mine[0]
    free = [f for f in pool if not f.get("assigned")] or pool
    same = [f for f in free if f["band"] == band] or free
    if skin:
        same = [f for f in same if f["skin"] == skin] or same
    emb = await asyncio.to_thread(face_id.embeddings, [f["path"] for f in same] + [p for p in avoid if p])
    def worst(f):
        v = emb.get(f["path"])
        sims = [sum(x * y for x, y in zip(v, emb[p])) for p in avoid if v and emb.get(p)]
        return max(sims) if sims else 0.0
    best = min(same, key=worst)
    await db.face_refs.update_one({"_id": best["_id"]}, {"$addToSet": {"assigned": owner_key}})
    return best


def portrait_prompt(base_prompt: str, gender: str = "") -> str:
    # "hair, beard, costume" for every character drew beards on women (Sharmishta, Chitrangada, 2026-10-27): the word
    # "beard" is never sent for a woman, and her face is stated beardless
    if gender == "f":
        return (base_prompt + " Use the face of the person in the reference image exactly — the same face shape, eyes, "
                "nose, mouth and skin tone — and give her the age, hair, costume and build described above. She is a "
                "woman: a smooth woman's face with no beard, no moustache and no facial hair.")
    return (base_prompt + " Use the face of the person in the reference image exactly — the same face shape, eyes, nose, "
            "mouth and skin tone — and give them the age, hair, beard, costume and build described above.")


async def portrait(story_id: str, index: int, c: dict, face: dict, base_prompt: str, seed: int) -> Path:
    """Draw a full-figure character portrait from its assigned face (repair tool, scene mode, face as the reference)."""
    from services import cast_design, studio_repair
    g = face.get("gender") or cast_design.gender(c)  # the set face's gender (picked to match), else the description's
    return await studio_repair.scene(story_id, index, [face["path"]], portrait_prompt(base_prompt, g), seed,
                                     width=768, height=1344)


async def redraw_library(char_ids: list, style: str = "painterly_cinematic", note=None) -> list:
    """Redraw library characters from assigned set faces. The new portrait gets a NEW file (stories that already pinned
    the old one keep it — a render in progress never changes under its feet); the library entry points at the new one."""
    import asyncio
    from services import assets, cast_builder, character_library, face_id, render_opts
    style_text = render_opts.ART_STYLES.get(style) or style
    done = []
    chars = [c async for c in db.characters.find({"_id": {"$in": char_ids}})]
    avoid = []
    for k, c in enumerate(chars):
        cc = {"id": c["_id"], "name": c["name"], "description": c.get("description", "")}
        face = await pick(cc, style, avoid, f"{c['owner_id']}:{c['_id']}")
        if not face:
            done.append({"name": c["name"], "error": "no set face"})
            continue
        if note:
            await note(f"Redrawing {c['name']} from set face {face['_id']}")
        base = cast_builder.PORTRAIT.format(style=style_text, name=c["name"], desc=c.get("description", "")[:900])
        try:
            img = await portrait("library", 700 + k, cc, face, base,
                                 int(hashlib.sha256(f"lib:{c['_id']}:{face['_id']}".encode()).hexdigest()[:8], 16))
        except Exception as e:
            done.append({"name": c["name"], "error": str(e)[:160]})
            continue
        dest = character_library._dir(c["owner_id"]) / f"{c['_id']}_{style}_f1.png"
        dest.write_bytes(Path(img).read_bytes())
        cut = dest.with_name(f"{dest.stem}_cut.png")
        res = await asyncio.to_thread(assets._cutout, dest, cut)
        old = (c.get("portraits") or {}).get(style)
        sim_face = await asyncio.to_thread(face_id.similarity, dest, face["path"])
        sim_old = await asyncio.to_thread(face_id.similarity, dest, old) if old else None
        await db.characters.update_one({"_id": c["_id"]}, {"$set": {
            f"portraits.{style}": str(dest), **({f"cutouts.{style}": str(cut)} if res.get("ok") else {}),
            f"portraits_before_faces.{style}": old, "face_ref": face["_id"], "updated_at": utcnow()}})
        avoid.append(str(dest))
        done.append({"name": c["name"], "face": face["_id"], "portrait": str(dest),
                     "matches_face": sim_face, "vs_old_portrait": sim_old})
    print(f"[faces] library redraw: {json.dumps(done, default=str)[:600]}", flush=True)
    return done
