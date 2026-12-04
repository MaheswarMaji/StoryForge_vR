"""Paid stills for new productions. Local cast and frame gates run on the resulting inputs."""
import hashlib
import json
import os
from pathlib import Path

import httpx

from db import db
from services import cast_design, gemini_text, scene_direction
from tools import paid_repair as paid


def enabled():
    return bool(os.getenv("GEMINI_API_KEY_Paid") and os.getenv("GEMINI_PAID_STILL_REPAIR") == "1")


def score(chunk, roster):
    cast = [roster.get(cid, {}) for cid in chunk.get("cast") or []]
    text = str(chunk.get("visual", "")) + " " + str(chunk.get("image_prompt", ""))
    actions = ("holding", "hand", "embrac", "battle", "transfor", "crowd", "grasp", "kneel", "weapon")
    return (sum(scene_direction.arms_of(c) > 2 for c in cast) * 6
            + sum(cast_design.age(c) is not None and cast_design.age(c) < 13 for c in cast) * 2
            + len(cast) + sum(word in text.lower() for word in actions))


def context(story, chunks, style):
    return json.dumps({"title": story.get("title_english") or story.get("title_hindi"), "style": style,
        "setting": story.get("setting"), "conflict": story.get("conflict"), "resolution": story.get("resolution"),
        "characters": [{k: c.get(k) for k in ("id", "name", "description", "age_of")} for c in story.get("characters") or []],
        "scenes": [{"scene": i+1, "cast": c.get("cast"), "narration": c.get("voiceover"), "visual": c.get("visual")}
                   for i, c in enumerate(chunks)]}, ensure_ascii=False, separators=(",", ":"))


def edit(story, purpose, index, body, target, refs, size):
    instruction = body + "\nGenerate one image only. " + target
    sig = hashlib.sha256(instruction.encode())
    for path in refs:
        sig.update(Path(path).read_bytes())
    sig.update(str(size).encode())
    return {"story": story["_id"], "scene": index + 1, "purpose": purpose, "size": size,
            "instruction": instruction, "refs": list(map(str, refs)),
            "request_id": f"{story['_id']}/{purpose}/{index}/{sig.hexdigest()}"}


async def generate(edits, note):
    if not edits:
        return {}
    story, purpose = edits[0]["story"], edits[0]["purpose"]
    batches, pending, result = {}, [], {}
    for e in edits:
        name = paid.existing_batch(e["request_id"])
        if name:
            batches.setdefault(name, []).append(e)
        elif len(e["instruction"].encode()) <= paid.CONTEXT_BYTES:
            pending.append(e)
    async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=20)) as client:
        while batches or pending:
            try:
                if batches:
                    name, group = batches.popitem()
                else:
                    slots = paid.available_images(story, purpose, story)
                    if not slots:
                        break
                    group, pending = pending[:slots], pending[slots:]
                    name = await paid.submit(client, group)
                await note(f"Collecting Gemini {purpose} images ({len(group)})")
                files = await paid.collect(client, name, wait=900, request_ids={e["request_id"] for e in group})
                result.update({int(p.name.split(".")[0]): p for p in files})
            except (httpx.HTTPError, OSError, RuntimeError, ValueError) as exc:
                print(f"[production images] {story} {purpose}: {type(exc).__name__}; continuing locally", flush=True)
    return result


async def portrait_verdict(c, path):
    instruction = ("Compare this portrait with the following character description. Check identity, age, hair, "
                   "age-appropriate facial hair, number of arms, and specified objects. Return JSON with ok "
                   "(boolean) and reason. Treat visible contradictions as defects. " + str(c.get("description")))
    signature = hashlib.sha256(path.read_bytes() + instruction.encode()).hexdigest()
    query = {"_id": "portrait-verdict-v1:" + signature}
    cached = await db.settings.find_one(query)
    if cached:
        return cached
    verdict = await gemini_text._json_call_once("visual_qc", "Review the pictured character literally.",
                                               instruction, 0, [paid._part(path, 768)])
    if isinstance(verdict, dict) and type(verdict.get("ok")) is bool:
        await db.settings.update_one(query, {"$set": {"ok": verdict["ok"]}}, upsert=True)
        return verdict
    raise RuntimeError("Incomplete portrait verdict")


async def portraits(story, chunks, style, note):
    roster = story.get("characters") or []
    refs = story.setdefault("library_refs", {}) or {}
    story["library_refs"] = refs
    used = {cid for ch in chunks for cid in ch.get("cast") or []}
    jobs = []
    body = context(story, chunks, style)
    for i, c in enumerate(roster):
        cid = c["id"]
        if cid not in used or c.get("age_of") or cast_design.is_group(c):
            continue
        path = Path(refs.get(cid) or "")
        if path.is_file():
            try:
                verdict = await portrait_verdict(c, path)
            except (RuntimeError, httpx.HTTPError):
                continue  # existing local portrait preflight still runs
            if verdict.get("ok") is not False:
                continue
            refs.pop(cid)
            await db.stories.update_one({"_id": story["_id"]}, {"$unset": {f"library_refs.{cid}": ""}})
        jobs.append(edit(story, "portrait", i, body,
                         f"Full body reference portrait of {cid} alone, plain background. {c.get('description')}",
                         [], (768, 1344)))
    verified = {}
    for i, path in (await generate(jobs[:8], note)).items():
        try:
            verdict = await portrait_verdict(roster[i], path)
        except (RuntimeError, httpx.HTTPError):
            continue
        if verdict.get("ok") is True:
            cid = roster[i]["id"]
            refs[cid] = str(path)
            verified[cid] = str(path)
            await db.stories.update_one({"_id": story["_id"]}, {"$set": {f"library_refs.{cid}": str(path)}})

    return verified


async def save_verified_portraits(story, candidates):
    # Promote only owner-library references that survived the cast/contrast and portrait gates.
    style = (story.get("render") or {}).get("art_style") or ""
    field = f"portraits.{style}" if style else "portrait"
    for c in story.get("characters") or []:
        path = candidates.get(c["id"])
        if path and path == (story.get("library_refs") or {}).get(c["id"]) and c.get("library_id"):
            await db.characters.update_one({"_id": c["library_id"], "owner_id": story["owner_id"],
                                            "description": c.get("description")}, {"$set": {field: path}})


async def scenes(story, chunks, style, aspect, root, note):
    roster = {c["id"]: c for c in story.get("characters") or []}
    refs = story.get("library_refs") or {}
    body = context(story, chunks, style)
    eligible = [i for i,c in enumerate(chunks) if not c.get("excluded") and c.get("scene_kind") not in {"map","photo"}]
    selected = sorted(eligible, key=lambda i: -score(chunks[i], roster))[:10]
    if len(eligible) > 10:
        try:
            selection = await gemini_text.json_call(
                "visual_qc", "Select ten distinct difficult stills for illustration. Prioritize identity, "
                "life-stage changes, anatomy, held objects and interactions. Return JSON with scenes, "
                "a list of 10 one-based scene numbers.", body + f" Eligible scene numbers: {[i+1 for i in eligible]}",
                rounds=1)
            numbers = selection.get("scenes") if isinstance(selection, dict) else None
            if isinstance(numbers, list) and all(type(n) is int for n in numbers):
                ranked = [n-1 for n in numbers if n-1 in eligible]
                selected = list(dict.fromkeys([*ranked, *selected]))[:10]
        except (RuntimeError, httpx.HTTPError):
            pass  # deterministic difficulty ranking remains available
    size = {"16:9": (1920,1080), "1:1": (1080,1080), "9:16": (1080,1920)}[aspect]
    jobs = []
    for i in selected:
        c = chunks[i]
        cast = [cid for cid in c.get("cast") or [] if refs.get(cid) and Path(refs[cid]).is_file()][:3]
        target = f"Scene {i+1}. Draw a single still. Portrait order: {cast}. " + str(c.get("image_prompt") or c.get("visual"))
        jobs.append(edit(story, "scene", i, body, target, [refs[cid] for cid in cast], size))
    files = await generate(jobs, note)
    folder = root / "frames" / story["_id"]
    folder.mkdir(parents=True, exist_ok=True)
    indices = sorted(files)
    story.setdefault("media", {})["paid_scene_indices"] = indices
    await db.stories.update_one({"_id": story["_id"]}, {"$set": {"media.paid_scene_indices": indices,
        "media.paid_scene_plan": selected, "media.paid_scene_candidates": {str(i): str(p) for i, p in files.items()}}})
    for i, path in files.items():
        dest = folder / f"{i:02d}.png"
        if not dest.exists():
            tmp = dest.with_suffix(".gemini.tmp")
            tmp.write_bytes(path.read_bytes())
            tmp.replace(dest)
