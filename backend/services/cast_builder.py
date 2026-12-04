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
from services import cast_design, face_id, render_opts

PORTRAIT = ("{style}. Character reference sheet portrait of {name}: {desc}. Exactly one figure, standing, full body, facing "
            "the viewer, whole head and feet visible, plain light neutral background, no other people, no text.")


def _style(story: dict) -> str:
    return (story.get("render") or {}).get("art_style") or ""


CONTRAST_MARGIN = 0.02  # a contrast re-render must lower the similarity by at least this much to replace a portrait


async def build(story: dict, note=None, look_alikes: bool = True) -> dict:
    from services import assets
    sid, key = story["_id"], _style(story)
    style_text = render_opts.art_style(story, {})
    refs = dict(story.get("library_refs") or {})
    todo = [c for c in story.get("characters") or [] if isinstance(c, dict) and c.get("id")
            and not (refs.get(c["id"]) and Path(refs[c["id"]]).is_file())]
    report = {"built": [], "reused": sorted(refs), "contrast": []}
    todo = [c for c in todo if not c.get("age_of")]  # an older self is drawn from its young portrait (below)
    await _portrait_edits(story, refs, key, note)
    if todo:
        if note:
            await note(f"Building {len(todo)} character portrait(s) before any scene")
        # every new face is specified, and differs from the cast's other faces (cast_design: one default face otherwise)
        traits = cast_design.face_traits(todo, {c["id"]: c["face_traits"] for c in story.get("characters") or []
                                                if isinstance(c, dict) and c.get("face_traits")})
        items = [{"id": re.sub(r"[^a-z0-9_]+", "_", c["id"].lower())[:40], "width": 768, "height": 1344,
                  "prompt": PORTRAIT.format(style=style_text, name=c.get("name"), desc=str(c.get("description") or "")[:900])
                  + (" " + traits[c["id"]] if c["id"] in traits else ""),
                  "seed": int(hashlib.sha256(f"{sid}:{c['id']}".encode()).hexdigest()[:8], 16)} for c in todo]
        out = await _from_faces(story, todo, items, refs, key, report)  # each character from its own set face
        rest = [it for it in items if it["id"] not in out]
        if rest:  # no face set yet / a face portrait failed: the text-only portrait
            out.update(await assets.render_now(sid, rest))
        for c, it in zip(todo, items):
            if it["id"] in out:
                refs[c["id"]] = await _keep(story, c, out[it["id"]], key)
                report["built"].append(c.get("name"))
    # look-alike check of the whole cast, local and deterministic (services/likeness.py — DINOv2; the vision LLMs
    # missed even an identical pair). Each confusable pair: the less central character (later in the cast) gets ONE
    # contrast re-render, kept for this story only (a library portrait is never overwritten by a contrast variant).
    chars = [c for c in story.get("characters") or [] if refs.get(c.get("id"))]
    if len(chars) >= 2 and look_alikes:  # a restage keeps the portraits its finished scenes were drawn with
        try:
            from services import likeness
            import asyncio
            chars = [c for c in chars if not c.get("age_of")]
            order = {c["id"]: k for k, c in enumerate(chars)}
            ports = {c["id"]: refs[c["id"]] for c in chars}
            pairs = await asyncio.to_thread(likeness.confusable, ports)
            # by face too (services/face_id): Yayati~Puru passed the whole-image check at 0.63 ArcFace — same man
            faces = await asyncio.to_thread(face_id.confusable, ports)
            report["likeness"] = [list(p) for p in pairs]
            report["face_likeness"] = [list(p) for p in faces]
            # a disguise is meant to share its wearer's face (the reveal) — never "corrected" apart
            forms = {frozenset((c["id"], c["form_of"])) for c in chars if c.get("form_of")}
            pairs = [p for p in pairs if frozenset(p[:2]) not in forms]
            faces = [p for p in faces if frozenset(p[:2]) not in forms]
            report["face_likeness"] = [list(p) for p in faces]
            metric = {frozenset((a, b)): "image" for a, b, _ in pairs}
            pairs = list(pairs) + [p for p in faces if frozenset(p[:2]) not in metric]
            metric.update({frozenset((a, b)): "face" for a, b, _ in faces if frozenset((a, b)) not in metric})
            # only two individual people can be confused for each other: two armies (Vishwamitra's royal vs defender
            # soldiers, 0.92) were "contrasted" on every run, each new portrait changed the stills request and the
            # whole 24-scene batch was redrawn from scratch (3 times on 2026-10-27)
            human = {c["id"] for c in chars if cast_design._human(c)}
            pairs = [p for p in pairs if p[0] in human and p[1] in human]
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
                    # a fresh face sheet that avoids the other character's traits
                    alt = cast_design.face_traits([{**c, "id": f"{j}:contrast"}],
                                                  {other: o.get("face_traits") or {"_g": cast_design.gender(o)}}).get(f"{j}:contrast", "")
                    items.append({"id": re.sub(r"[^a-z0-9_]+", "_", j.lower())[:40] + "_c", "width": 768, "height": 1344,
                                  "prompt": PORTRAIT.format(style=style_text, name=c.get("name"), desc=str(c.get("description") or "")[:800])
                                  + f" {alt} {c.get('name')} must look clearly different from {o.get('name')} ({str(o.get('description') or '')[:160]}):"
                                    " a different face shape, nose, eyebrows, age, hairstyle, build and a costume colour that "
                                  + f"{o.get('name')} does not wear.",
                                  "seed": int(hashlib.sha256(f"{sid}:{j}:contrast".encode()).hexdigest()[:8], 16)})
                out2 = await assets.render_now(sid, items)
                for (j, (other, sim)), it in zip(redo.items(), items):
                    if it["id"] not in out2:
                        continue
                    if metric.get(frozenset((j, other))) == "face":
                        new_sim = await asyncio.to_thread(face_id.similarity, out2[it["id"]], refs[other])
                        new_sim = 1.0 if new_sim is None else new_sim  # no detectable face: not an improvement
                    else:
                        new_sim = float(await asyncio.to_thread(lambda: likeness.embed(out2[it["id"]]) @ likeness.embed(refs[other])))
                    # keep the contrast portrait only when it really is more distinct (0.924 → 0.924 was "kept")
                    kept = new_sim < sim - CONTRAST_MARGIN
                    if kept:
                        refs[j] = await _keep(story, by[j], out2[it["id"]], key, story_only=True)
                    report["contrast"].append({"name": by[j].get("name"), "vs": by[other].get("name"),
                                               "before": sim, "after": round(new_sim, 3), "kept": kept})
        except Exception as e:
            report["likeness_error"] = str(e)[:160]
    story["library_refs"] = refs
    try:
        report["age_variants"] = await _age_variants(story, refs, key, note)
    except Exception as e:
        report["age_variants_error"] = str(e)[:160]
    await db.stories.update_one({"_id": sid}, {"$set": {"library_refs": refs, "media.cast_build": report,
                                                        "characters": story.get("characters") or []}})
    return report


async def _portrait_edits(story: dict, refs: dict, style_key: str, note=None):
    """A story may ask for its copy of a library portrait to be changed (character.portrait_edit: an instruction —
    2026-10-26: the standard Indra stands beside Airavata, and the elephant had no place at Dadhichi's sacrificial
    fire). One instruction edit per character, saved for this story only; the library portrait is never touched."""
    from services import studio_repair
    if not any(isinstance(c, dict) and c.get("portrait_edit") for c in story.get("characters") or []):
        return
    for k, c in enumerate(story.get("characters") or []):
        if not (isinstance(c, dict) and c.get("portrait_edit") and refs.get(c.get("id"))):
            continue
        done = c.get("portrait_edit_done") or {}
        if done.get("instruction") == c["portrait_edit"] and Path(done.get("path") or "").is_file():
            refs[c["id"]] = done["path"]
            continue
        if note:
            await note(f"Adjusting {c.get('name')}'s library portrait for this story")
        try:
            img = await studio_repair.edit(story["_id"], 880 + k, Path(refs[c["id"]]), c["portrait_edit"] +
                                           " Keep the same person, face, costume, pose, framing and plain background.",
                                           int(hashlib.sha256(f"{story['_id']}:{c['id']}:edit".encode()).hexdigest()[:8], 16))
        except Exception as e:
            print(f"[cast] portrait edit for {c.get('id')} failed: {str(e)[:160]}", flush=True)
            continue
        refs[c["id"]] = await _keep(story, c, Path(img), style_key, story_only=True)
        c["portrait_edit_done"] = {"instruction": c["portrait_edit"], "path": refs[c["id"]]}
    await db.stories.update_one({"_id": story["_id"]}, {"$set": {"characters": story.get("characters") or [],
                                                                  "library_refs": refs}})


async def _from_faces(story: dict, todo: list, items: list, refs: dict, style_key: str, report: dict) -> dict:
    """Portraits drawn from the reference face set (services/face_refs): {item id: image}. Faces are picked to be
    least like the cast's existing portraits and each other."""
    import asyncio
    from services import face_refs
    style = style_key or "painterly_cinematic"
    if not face_refs.ENABLED or not await db.face_refs.count_documents({"style": style}):
        return {}  # turned off (owner 2026-10-27): the caller draws the text-only portrait
    avoid = [p for p in refs.values() if p and Path(p).is_file()]
    picks = []
    for c, it in zip(todo, items):
        face = await face_refs.pick(c, style, avoid, f"story:{story['_id']}:{c['id']}") if cast_design._human(c) else None
        if face:
            avoid.append(face["path"])
            picks.append((c, it, face))
    res = await asyncio.gather(*[face_refs.portrait(story["_id"], 800 + k, c, face, it["prompt"], it["seed"])
                                 for k, (c, it, face) in enumerate(picks)], return_exceptions=True)
    out = {}
    for (c, it, face), img in zip(picks, res):
        if isinstance(img, Exception) or not img:
            print(f"[cast] face portrait for {c.get('id')} failed: {str(img)[:160]}", flush=True)
            continue
        out[it["id"]] = Path(img)
        c["face_ref"] = face["_id"]
        report.setdefault("faces", {})[c.get("name")] = face["_id"]
    return out


async def _age_variants(story: dict, refs: dict, style_key: str, note=None) -> dict:
    """Life stages (services/life_stages): every age the story shows a character at becomes its own character and
    library entry, drawn by chained instruction edits from the nearest drawn stage (same face, new age, a costume of
    its own), each take judged by the calibrated identity gate. Scenes are cast with the right stage.
    Returns {variant id: {stage, scenes, verdict, takes}}."""
    import asyncio
    from services import character_library, face_id, life_stages, studio_repair
    sid = story["_id"]
    chunks = (story.get("script") or {}).get("chunks") or []
    from services.recovery import restore_stage_characters
    restore_stage_characters(story)
    plan = life_stages.plan(story, chunks)
    # stages the owner's package declares itself (a character with age_of + stage and its scenes in story.age_states:
    # "Vishwamitra in austerity") are drawn the same way — from the base portrait, through the identity gate
    for c in story.get("characters") or []:
        sc = (story.get("age_states") or {}).get(c.get("id")) if isinstance(c, dict) else None
        if c.get("age_of") and c.get("stage") and sc and c["id"] == f"{c['age_of']}_{c['stage']}":
            plan.setdefault(c["age_of"], {}).update({i: c["stage"] for i in sc})
    if not plan:
        return {}
    cal = await life_stages.calibration()
    chars = story.setdefault("characters", [])
    by = {c.get("id"): c for c in chars if isinstance(c, dict)}
    states, report, k = dict(story.get("age_states") or {}), {}, 0
    for base_id, scenes in plan.items():
        base = by[base_id]
        if not (refs.get(base_id) and Path(refs[base_id]).is_file()):
            continue
        from services.cast_design import age
        # a base without "NN years old" (the standard Arjuna: "young … warrior prince") gave stage "" and crashed every
        # stage of the story ("'' is not in list" — Arjuna was drawn young in all 23 adult scenes, 2026-10-28)
        b_stage = life_stages.stage_of(age(base) if age(base) is not None else life_stages.implied_age(base))
        needed = sorted(set(scenes.values()), key=lambda p: (life_stages.STAGES.index(p.split("_")[0]), p))
        drawn = {b_stage: Path(refs[base_id])}  # stage -> image (chain sources, incl. unsaved stepping stones)
        for target in needed:
            vid = f"{base_id}_{target}"
            v = by.get(vid)
            texts = [f"{chunks[i].get('visual') or ''} {chunks[i].get('video_prompt') or ''}" for i, st in scenes.items()
                     if st == target]
            if not v:
                v = life_stages.variant(base, target, [c for c in chars if c.get("id") != base_id], texts, k)
                v["description"] = v["description"]  # costume chosen against the whole cast incl. earlier periods
                lib = await db.characters.find_one({"owner_id": story.get("owner_id"), "name": v["name"]})
                if not lib:
                    lib = await character_library.create(story.get("owner_id"), v["name"], v["description"], v["aliases"],
                                                         source=f"{target} stage of {base.get('name')} (story {sid})")
                else:  # the library entry follows the corrected description (an older one may contradict itself)
                    await db.characters.update_one({"_id": lib["_id"]}, {"$set": {"description": v["description"],
                                                                                  "aliases": v["aliases"]}})
                v["library_id"] = lib["_id"]
                chars.append(v)
                by[vid] = v
            states[vid] = sorted(i for i, st in scenes.items() if st == target)
            if refs.get(vid) and Path(refs[vid]).is_file():
                drawn[target] = Path(refs[vid])
                continue
            # chain: step through the stages between the nearest drawn one and the target (calibrated method)
            order = life_stages.STAGES
            src_stage = min(drawn, key=lambda st: (life_stages.gap(st, target), st != target.split("_")[0]))
            a, b = order.index(src_stage.split("_")[0]), order.index(target.split("_")[0])
            step = 1 if b > a else -1
            path = ([order[j] for j in range(a + step, b, step)] if cal.get("method") == "chain" and a != b else []) \
                + [target]  # stepping stones (unsaved) then the period itself
            if note:
                await note(f"Drawing {v['name']} ({' → '.join([src_stage] + path)}) from {base.get('name')}'s portrait")
            src, prev, best = drawn[src_stage], src_stage, None
            for st in path:
                sv = v if st == target else life_stages.variant(base, st, [c for c in chars if c.get("id") != base_id], [], k)
                others = [Path(p) for cid, p in refs.items() if p and cid != base_id and not cid.startswith(f"{base_id}_")
                          and Path(p).is_file()]
                best = None
                for take in range(3 if st == target else 1):
                    k += 1
                    try:
                        img = Path(await studio_repair.edit(
                            sid, 900 + k, src, life_stages.edit_instruction(sv, base, take),
                            int(hashlib.sha256(f"{sid}:{sv['id']}:{take}".encode()).hexdigest()[:8], 16)))
                    except Exception as e:
                        print(f"[cast] {sv['id']} take {take + 1} failed: {str(e)[:160]}", flush=True)
                        continue
                    own = await asyncio.to_thread(face_id.similarity, img, src)
                    oth = [await asyncio.to_thread(face_id.similarity, img, o) for o in others]
                    verdict = life_stages.judge(own, oth, life_stages.gap(st, prev), cal)
                    if best is None or (verdict["margin"] or -9) > (best[1]["margin"] or -9):
                        best = (img, verdict, take + 1)
                    if verdict["ok"]:
                        break
                if not best:
                    break
                drawn[st], src, prev = best[0], best[0], st
            if not best or target not in drawn:
                states.pop(vid, None)
                report[vid] = {"stage": target, "error": "not drawn"}
                continue
            refs[vid] = await _keep(story, v, best[0], style_key)
            v["identity"] = best[1]
            report[vid] = {"stage": target, "scenes": [i + 1 for i in states[vid]], "takes": best[2], **best[1],
                           "costume": v.get("costume")}
            print(f"[cast] {v['name']}: {report[vid]}", flush=True)
    story["age_states"] = {x: s for x, s in states.items() if refs.get(x)}
    changed = cast_design.apply_states(story, chunks)
    await db.stories.update_one({"_id": sid}, {"$set": {"characters": chars, "age_states": story["age_states"],
                                                        "script.chunks": chunks, "library_refs": refs}})
    return report | ({"recast_scenes": len(changed)} if changed else {})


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
