"""Import the owner's "Vishwamitra vs Vasishta: The Battle for Nandini" package (vishwamitra_nandini_20261026.py) as one
verbatim StoryForge story, rendered after the Kapila series. Verifies BEFORE writing: the script ↔ visual consistency
check, the render's own cast reconciliation + life-stage mapping, and the library adoption (dry run). Idempotent.
Run with the storyforge env from backend/:  python ../ops/productions/import_vishwamitra_nandini_20261026.py [--write]
"""
import asyncio
import copy
import sys

sys.path.insert(0, "/home/siddhesh/apps/storyforge/backend")
sys.path.insert(0, "/home/siddhesh/apps/storyforge/ops/productions")
import dotenv  # noqa: E402

dotenv.load_dotenv("/home/siddhesh/apps/storyforge/backend/.env")
import vishwamitra_nandini_20261026 as P  # noqa: E402

BOOK_ID = "owner-package-vishwamitra-nandini-20261026"
TEMPLATE_STORY = "6adea9dcfbf088dab26cc366"  # Kapila part 1: same owner, channel and category
WORDS_PER_SECOND = 1.68
REPLACES = "6adf3d2925608b2ba1e87e2a"       # the autopilot's garbled "Kamadhenu and Vishwamitra / King Trishanku" topic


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
    chunks = [{"voiceover": line, "visual": vis, "video_prompt": P.CLIP.get(n + 1, vis), "cast": list(cast), "shot": shot,
               "camera": cam, "beat": beat, "emotion": emo, "voice": P.V[spk], "speaker": spk}
              for n, (spk, line, vis, cast, shot, cam, beat, emo) in enumerate(rows)]
    clip_scenes = sorted(n - 1 for n in P.CLIP)
    words = sum(len(r[1].split()) for r in rows)
    target = int(round(words / WORDS_PER_SECOND / 10.0) * 10)
    characters = [dict(c) for c in P.CHARACTERS]
    age_states = {k: [n - 1 for n in v] for k, v in P.STAGE_SCENES.items()}
    print(f"{len(chunks)} scenes, {words} words → ~{target}s, AI clips at {[i + 1 for i in clip_scenes]}")

    # verify exactly what the render will see
    probe = {"_id": "probe", "owner_id": tpl["owner_id"], "characters": copy.deepcopy(characters),
             "script": {"chunks": copy.deepcopy(chunks)}, "age_states": age_states, "render": {"art_style": "painterly_cinematic"}}
    scene_direction.reconcile_cast(probe, probe["script"]["chunks"])
    cast_design.apply_states(probe, probe["script"]["chunks"])
    final = {i + 1: ch["cast"] for i, ch in enumerate(probe["script"]["chunks"])}
    issues = script_consistency.check(probe, probe["script"]["chunks"], fix=False)
    adopted = await script_consistency.adopt_library(copy.deepcopy(probe), copy.deepcopy(probe["script"]["chunks"]), write=False)
    wrong_stage = [n for n, c in final.items() if ("vishwamitra_middle_ascetic" in c) != (n in P.STAGE_SCENES["vishwamitra_middle_ascetic"])
                   or (n in P.STAGE_SCENES["vishwamitra_middle_ascetic"] and "vishwamitra" in c)]
    changed = {n: (sorted(chunks[n - 1]["cast"]), sorted(c)) for n, c in final.items() if sorted(c) != sorted(chunks[n - 1]["cast"])
               and not (n in P.STAGE_SCENES["vishwamitra_middle_ascetic"])}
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
                  source="Owner production package (verbatim screenplay) — Valmiki Ramayana, Bala Kanda 51-56",
                  mode="clip", clip_engine="studio", clip_scenes=clip_scenes,
                  render={"art_style": "painterly_cinematic", "aspect": "16:9", "multishot": "off", "sfx": "auto",
                          "motion": "parallax", "transition": "dissolve", "finish": "cinematic"},
                  source_text=P.SOURCE, emotional_tone="awe, conflict, humility, transformation",
                  target_audience="Indian mythology viewers, families, young adults", estimated_length=f"{target}s",
                  status="script_ready", stage=f"Owner package imported verbatim ({len(chunks)} scenes, {len(clip_scenes)} AI clips)",
                  script={"chunks": chunks, "imported_verbatim": True, "title_hindi": P.TITLE_HI, "title_english": P.TITLE_EN,
                          "thumbnail_text": P.THUMB, "description": P.DESCRIPTION},
                  characters=characters)
    doc = story.to_mongo()
    doc.update({"autopilot": True, "autopilot_rescripted": True, "render_priority": 4, "age_states": age_states})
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
    await db.stories.update_one({"_id": REPLACES}, {"$set": {"hold": True, "stage": f"Superseded by the owner's package {story.id}"}})
    print("imported:", story.id)


asyncio.run(main("--write" in sys.argv))
