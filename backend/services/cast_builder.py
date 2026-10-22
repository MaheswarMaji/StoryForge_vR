"""Build every character distinctly at the very beginning of a render (owner review 2026-10-22: "Same identity is
playing all roles … build all characters distinctly at the very beginning — it was in-build in the earlier version").

For each story character without a portrait in the story's art style: one reference portrait (full figure, front, plain
background) rendered in ONE studio session for the whole cast (services/assets.render_now). Then a single vision
review of all portraits side by side: look-alikes get ONE re-render with a contrast instruction. The portraits become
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
    from services import assets, character_library, director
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
    # one side-by-side distinctness review of the whole cast (Gemini vision; skipped when unavailable)
    chars = [c for c in story.get("characters") or [] if refs.get(c.get("id"))]
    if len(chars) >= 2 and director.enabled():
        try:
            listing = "; ".join(f"image {k + 1} = {c.get('name')}" for k, c in enumerate(chars))
            out = await director.ask(
                f"These are the reference portraits of the cast of one video ({listing}). Each character must be "
                "instantly distinguishable from every other (face, age, hair, beard, build, costume colours). List the "
                "pairs that a viewer could confuse. Return {\"confusable\": [[i, j, \"why\"]]} with 1-based image numbers; "
                "empty when all are distinct.", images=[Path(refs[c["id"]]) for c in chars], require_cloud=True)
            redo = {}
            for row in out.get("confusable") or []:
                try:
                    j = int(row[1]) - 1
                    redo.setdefault(j, str(row[2])[:200] if len(row) > 2 else "")
                except (TypeError, ValueError, IndexError):
                    continue
            if redo:
                items = []
                for j, why in redo.items():
                    c = chars[j]
                    others = ", ".join(o.get("name") for o in chars if o is not c)
                    items.append({"id": re.sub(r"[^a-z0-9_]+", "_", c["id"].lower())[:40] + "_c", "width": 768, "height": 1344,
                                  "prompt": PORTRAIT.format(style=style_text, name=c.get("name"), desc=str(c.get("description") or "")[:800])
                                  + f" Make {c.get('name')} look clearly different from {others} ({why}).",
                                  "seed": int(hashlib.sha256(f"{sid}:{c['id']}:contrast".encode()).hexdigest()[:8], 16)})
                out2 = await assets.render_now(sid, items)
                for (j, _), it in zip(redo.items(), items):
                    if it["id"] in out2:
                        refs[chars[j]["id"]] = await _keep(story, chars[j], out2[it["id"]], key)
                        report["contrast"].append(chars[j].get("name"))
        except Exception as e:
            report["review"] = f"skipped: {str(e)[:120]}"
    await db.stories.update_one({"_id": sid}, {"$set": {"library_refs": refs, "media.cast_build": report}})
    story["library_refs"] = refs
    return report


async def _keep(story: dict, c: dict, img: Path, style_key: str) -> str:
    """Save the portrait: the character's library entry (per style) when it has one, else under the story."""
    from services import character_library
    lib = await db.characters.find_one({"_id": c.get("library_id")}) if c.get("library_id") else None
    if lib:
        dest = character_library._dir(lib["owner_id"]) / f"{lib['_id']}_{style_key or 'channel'}.png"
        shutil.copyfile(img, dest)
        if style_key:
            await db.characters.update_one({"_id": lib["_id"]}, {"$set": {f"portraits.{style_key}": str(dest), "updated_at": utcnow()}})
        return str(dest)
    dest = character_library._dir("stories") / f"{story['_id']}_{re.sub(r'[^a-z0-9_]+', '_', c['id'].lower())}.png"
    shutil.copyfile(img, dest)
    return str(dest)
