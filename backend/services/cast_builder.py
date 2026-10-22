"""Build every character distinctly at the very beginning of a render (owner review 2026-10-22: "Same identity is
playing all roles … build all characters distinctly at the very beginning — it was in-build in the earlier version").

For each story character without a portrait in the story's art style: one reference portrait (full figure, front, plain
background) rendered in ONE studio session for the whole cast (services/assets.render_now). Then a single vision
look-alike check of all portraits (services/likeness.py, local): look-alikes get ONE re-render with a contrast
instruction, kept only when measurably more distinct. The portraits become
story.library_refs → the stills batch's character references and the repair portraits, and are saved to the
character library entry (owner's / standard) for future videos. Bounded: at most one re-render round.
"""
import hashlib
import re
import shutil
from pathlib import Path

from db import db
from models import utcnow
from services import render_opts

PORTRAIT = ("{style}. Character reference sheet portrait of {name}: {desc}. Exactly one figure, standing, full body, facing "
            "the viewer, whole head and feet visible, plain light neutral background, no other people, no text.")


def _style(story: dict) -> str:
    return (story.get("render") or {}).get("art_style") or ""


async def build(story: dict, note=None) -> dict:
    from services import assets
    sid, key = story["_id"], _style(story)
    style_text = render_opts.art_style(story, {})
    refs = dict(story.get("library_refs") or {})
    todo = [c for c in story.get("characters") or [] if isinstance(c, dict) and c.get("id")
            and not (refs.get(c["id"]) and Path(refs[c["id"]]).is_file())]
    report = {"built": [], "reused": sorted(refs), "contrast": []}
    if todo:
        if note:
            await note(f"Building {len(todo)} character portrait(s) before any scene")
        items = [{"id": re.sub(r"[^a-z0-9_]+", "_", c["id"].lower())[:40], "width": 768, "height": 1344,
                  "prompt": PORTRAIT.format(style=style_text, name=c.get("name"), desc=str(c.get("description") or "")[:900]),
                  "seed": int(hashlib.sha256(f"{sid}:{c['id']}".encode()).hexdigest()[:8], 16)} for c in todo]
        out = await assets.render_now(sid, items)
        for c, it in zip(todo, items):
            if it["id"] in out:
                refs[c["id"]] = await _keep(story, c, out[it["id"]], key)
                report["built"].append(c.get("name"))
    # look-alike check of the whole cast, local and deterministic (services/likeness.py — DINOv2; the vision LLMs
    # missed even an identical pair). Each confusable pair: the less central character (later in the cast) gets ONE
    # contrast re-render, kept for this story only (a library portrait is never overwritten by a contrast variant).
    chars = [c for c in story.get("characters") or [] if refs.get(c.get("id"))]
    if len(chars) >= 2:
        try:
            from services import likeness
            import asyncio
            order = {c["id"]: k for k, c in enumerate(chars)}
            pairs = await asyncio.to_thread(likeness.confusable, {c["id"]: refs[c["id"]] for c in chars})
            report["likeness"] = [list(p) for p in pairs]
            redo = {}
            for a, b, sim in pairs:
                j = b if order[b] > order[a] else a
                if j not in redo:
                    redo[j] = (a if j == b else b, sim)
            if redo:
                by = {c["id"]: c for c in chars}
                if note:
                    await note(f"Look-alike portraits {[(by[j].get('name'), by[o].get('name')) for j, (o, _) in redo.items()]} — re-rendering for contrast")
                items = []
                for j, (other, sim) in redo.items():
                    c, o = by[j], by[other]
                    items.append({"id": re.sub(r"[^a-z0-9_]+", "_", j.lower())[:40] + "_c", "width": 768, "height": 1344,
                                  "prompt": PORTRAIT.format(style=style_text, name=c.get("name"), desc=str(c.get("description") or "")[:800])
                                  + f" {c.get('name')} must look clearly different from {o.get('name')} ({str(o.get('description') or '')[:160]}):"
                                    " a different face, age, hairstyle, build and a costume colour that "
                                  + f"{o.get('name')} does not wear.",
                                  "seed": int(hashlib.sha256(f"{sid}:{j}:contrast".encode()).hexdigest()[:8], 16)})
                out2 = await assets.render_now(sid, items)
                for (j, (other, sim)), it in zip(redo.items(), items):
                    if it["id"] not in out2:
                        continue
                    new_sim = float(await asyncio.to_thread(lambda: likeness.embed(out2[it["id"]]) @ likeness.embed(refs[other])))
                    if new_sim < sim:  # keep the contrast portrait only when it really is more distinct
                        refs[j] = await _keep(story, by[j], out2[it["id"]], key, story_only=True)
                    report["contrast"].append({"name": by[j].get("name"), "vs": by[other].get("name"),
                                               "before": sim, "after": round(new_sim, 3), "kept": new_sim < sim})
        except Exception as e:
            report["likeness_error"] = str(e)[:160]
    await db.stories.update_one({"_id": sid}, {"$set": {"library_refs": refs, "media.cast_build": report}})
    story["library_refs"] = refs
    return report


async def _keep(story: dict, c: dict, img: Path, style_key: str, story_only: bool = False) -> str:
    """Save the portrait: the character's library entry (per style) when it has one, else under the story."""
    from services import character_library
    lib = await db.characters.find_one({"_id": c.get("library_id")}) if c.get("library_id") and not story_only else None
    if lib:
        dest = character_library._dir(lib["owner_id"]) / f"{lib['_id']}_{style_key or 'channel'}.png"
        shutil.copyfile(img, dest)
        if style_key:
            await db.characters.update_one({"_id": lib["_id"]}, {"$set": {f"portraits.{style_key}": str(dest), "updated_at": utcnow()}})
        return str(dest)
    dest = character_library._dir("stories") / f"{story['_id']}_{re.sub(r'[^a-z0-9_]+', '_', c['id'].lower())}.png"
    shutil.copyfile(img, dest)
    return str(dest)
