"""Import the owner's "Arjuna vs Babruvahana" package (arjuna_babruvahana_20261027.py) as one verbatim StoryForge
story, rendered right after Vishwamitra (render_priority 3). Verifies BEFORE writing: the script ↔ visual consistency
check, the render's own cast reconciliation + life-stage mapping, and the library adoption (dry run). Idempotent.
Run with the storyforge env from backend/:  python ../ops/productions/import_arjuna_babruvahana_20261027.py [--write]
"""
import asyncio
import copy
import sys

sys.path.insert(0, "/home/siddhesh/apps/storyforge/backend")
sys.path.insert(0, "/home/siddhesh/apps/storyforge/ops/productions")
import dotenv  # noqa: E402

dotenv.load_dotenv("/home/siddhesh/apps/storyforge/backend/.env")
import arjuna_babruvahana_20261027 as P  # noqa: E402

BOOK_ID = "owner-package-arjuna-babruvahana-20261027"
TEMPLATE_STORY = "6adea9dcfbf088dab26cc366"  # Kapila part 1: same owner, channel and category
WORDS_PER_SECOND = 1.68
REPLACES_TITLE = "Arjuna vs Babruvahana: The Ultimate Sacrifice"  # the autopilot's garbled version


async def main(write: bool):
    from db import db
    from models import Story
    from services import cast_design, scene_direction, script_consistency
    old = await db.stories.find_one({"book_id": BOOK_ID}, {"_id": 1, "status": 1})
    if old:
        print("exists:", old)
        return
    tpl = await db.stories.find_one({"_id": TEMPLATE_STORY})
    rows = P.ROWS
    chunks = [{"voiceover": line, "visual": vis, "video_prompt": P.AI_CLIPS.get(n + 1, vis), "cast": list(cast), "shot": shot,
               "camera": cam, "beat": beat, "emotion": emo, "voice": P.V[spk], "speaker": spk}
              for n, (spk, line, vis, cast, shot, cam, beat, emo) in enumerate(rows)]
    clip_scenes = sorted(n - 1 for n in P.AI_CLIPS)
    words = sum(len(r[1].split()) for r in rows)
    target = int(round(words / WORDS_PER_SECOND / 10.0) * 10)
    from services import character_library
    characters, lib_refs = [], {}
    for c in P.CHARACTERS:
        c = dict(c)
        lib = await db.characters.find_one({"_id": c["library_id"]}) if c.get("library_id") else None
        if lib and not c.get("description"):          # standard character: the library's look and portrait
            c["description"] = lib.get("description", "")
            p = character_library.portrait_for(lib, "painterly_cinematic")
            if p:
                lib_refs[c["id"]] = p
        characters.append(c)
    age_states = {k: [n for n, r in enumerate(rows) if k.split("_")[0] in r[3]] if v == "all" else [n - 1 for n in v]
                  for k, v in P.STAGE_SCENES.items()}
    print(f"{len(chunks)} scenes, {words} words → ~{target}s, AI clips at {[i + 1 for i in clip_scenes]}")

    # verify exactly what the render will see
    probe = {"_id": "probe", "owner_id": tpl["owner_id"], "characters": copy.deepcopy(characters), "library_refs": lib_refs,
             "script": {"chunks": copy.deepcopy(chunks)}, "age_states": age_states, "render": {"art_style": "painterly_cinematic"}}
    scene_direction.reconcile_cast(probe, probe["script"]["chunks"])
    cast_design.apply_states(probe, probe["script"]["chunks"])
    final = {i + 1: ch["cast"] for i, ch in enumerate(probe["script"]["chunks"])}
    issues = script_consistency.check(probe, probe["script"]["chunks"], fix=False)
    adopted = await script_consistency.adopt_library(copy.deepcopy(probe), copy.deepcopy(probe["script"]["chunks"]), write=False)
    want = {n + 1 for n in age_states["arjuna_adult"]}
    wrong_stage = [n for n, c in final.items() if "arjuna" in c or (("arjuna_adult" in c) != (n in want))]
    swap = lambda c: sorted("arjuna_adult" if x == "arjuna" else x for x in c)
    changed = {n: (swap(chunks[n - 1]["cast"]), sorted(c)) for n, c in final.items() if sorted(c) != swap(chunks[n - 1]["cast"])}
    print("casts the render will change:", changed)
    print("stage mapping errors:", wrong_stage)
    print("consistency:", [(x["scene"], x["kind"], x["detail"][:90], x.get("blocking")) for x in issues])
    print("library adoption (dry):", adopted)
    if wrong_stage or any(x.get("blocking") for x in issues):
        print("NOT IMPORTED: fix the package rows first")
        return
    if not write:
        print("dry run only (pass --write to import)")
        return
    story = Story(book_id=BOOK_ID, channel_id=tpl["channel_id"], owner_id=tpl["owner_id"], title_hindi=P.TITLE_HI,
                  title_english=P.TITLE_EN, category=tpl.get("category", ""), target_seconds=target,
                  source="Owner production package (verbatim narration) — Mahabharata, Ashvamedhika Parva",
                  mode="clip", clip_engine="studio", clip_scenes=clip_scenes,
                  render={"art_style": "painterly_cinematic", "aspect": "16:9", "multishot": "off", "sfx": "auto",
                          "motion": "parallax", "transition": "dissolve", "finish": "cinematic"},
                  source_text=P.SOURCE, emotional_tone="heroism, conflict, grief, revelation, reunion",
                  target_audience="Indian mythology viewers, families, young adults", estimated_length=f"{target}s",
                  status="script_ready", stage=f"Owner package imported verbatim ({len(chunks)} scenes, {len(clip_scenes)} AI clips)",
                  script={"chunks": chunks, "imported_verbatim": True, "title_hindi": P.TITLE_HI, "title_english": P.TITLE_EN,
                          "thumbnail_text": P.THUMB, "description": P.DESCRIPTION},
                  characters=characters)
    doc = story.to_mongo()
    doc.update({"autopilot": True, "autopilot_rescripted": True, "render_priority": 3, "age_states": age_states, "library_refs": lib_refs})
    # until the API restarts with the Any-valued character model, non-text character fields wait in character_extras
    # (restored at the restart by ~/.cache/sfwork/restore_extras.py) so the running dashboard can load this story
    extras = {}
    for c in doc["characters"]:
        moved = {k: v for k, v in c.items() if not isinstance(v, str)}
        for k in moved:
            c.pop(k)
        if moved:
            extras[c["id"]] = moved
    if extras:
        doc["character_extras"] = extras
    await db.stories.insert_one(doc)
    await db.stories.update_many({"title_english": REPLACES_TITLE, "book_id": {"$ne": BOOK_ID}},
                                 {"$set": {"hold": True, "stage": f"Superseded by the owner's package {story.id}"}})
    for c in P.CHARACTERS:  # the owner's library entries take the package's look (no portrait drawn for them yet)
        if c.get("library_id") and c.get("description") and not str(c["library_id"]).startswith("std_"):
            await db.characters.update_one({"_id": c["library_id"]}, {"$set": {"description": c["description"]}})
    print("imported:", story.id)


asyncio.run(main("--write" in sys.argv))
