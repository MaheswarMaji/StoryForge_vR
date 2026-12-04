"""Import the owner's five-part Kapila series (kapila_series_20261026.py) as five verbatim StoryForge stories.

Faster + consistent, by design:
  * imported_verbatim: no LLM script writing, fact-check edits, storyline or virality rewrites (1-3 CPU-hours per video)
  * one shared cast pinned to the character library (Kardama, Devahuti, Manu, Shatarupa, Baby Kapila, Lord Kapila;
    Vishnu/Brahma/Narada reuse the standard portraits) — drawn once, reused by all five episodes
  * the series' recurring places registered as library subjects, drawn by the idle-time generator before the renders
  * autopilot=True + render_priority: the autopilot queues them for render in order, ahead of its own topics, one at a
    time; autopilot_rescripted=True so no automatic re-script can ever replace the owner's text
Idempotent: an episode that already exists (book_id + part) is left alone. Run with the storyforge env from backend/.
"""
import asyncio
import sys

sys.path.insert(0, "/home/siddhesh/apps/storyforge/backend")
sys.path.insert(0, "/home/siddhesh/apps/storyforge/ops/productions")
import dotenv  # noqa: E402

dotenv.load_dotenv("/home/siddhesh/apps/storyforge/backend/.env")
import kapila_series_20261026 as P  # noqa: E402

BOOK_ID = "owner-package-kapila-20261026"
TEMPLATE_STORY = "6adaf7ab464bead55f3a145d"  # Muchukunda owner package: same owner, channel and category
WORDS_PER_SECOND = 1.68                      # measured on the Muchukunda package render (526 words, 312.8 s)
LOCATIONS = [
 ("Kardama hermitage at Bindu Sarovara", "A humble thatched forest hermitage of a Vedic sage beneath an ancient banyan tree beside a lotus lake near the Sarasvati river, morning light, no people"),
 ("Bindu Sarovara lotus lake", "Sacred clear lake full of blooming pink and white lotuses surrounded by ancient forest trees, soft mist, golden light, no people"),
 ("Svayambhuva Manu royal palace courtyard", "Grand ancient Indian royal palace courtyard with carved sandstone pillars, silk banners and brass lamps, warm morning sun, no people"),
 ("Celestial palace vimana in the sky", "Magnificent ancient Indian celestial flying palace with golden pillars, lotus-shaped domes, balconies and terrace gardens floating among clouds, not a modern aircraft, no people"),
 ("Celestial vimana pillared hall", "Vast golden pillared hall inside a celestial palace with lotus carvings, open courtyards and reflecting pools, no people"),
 ("Kapila teaching tree in the hermitage", "Large ancient tree in a peaceful forest hermitage courtyard with a flat stone seat beneath it, sunlight filtering through the leaves, no people"),
]


async def main():
    from db import db
    from models import Story
    from services import asset_needs, character_library
    tpl = await db.stories.find_one({"_id": TEMPLATE_STORY})
    owner, channel_id, category = tpl["owner_id"], tpl["channel_id"], tpl.get("category", "")
    created = []
    for e in P.EPISODES:
        old = await db.stories.find_one({"book_id": BOOK_ID, "series.part": e["part"]}, {"_id": 1, "status": 1})
        if old:
            print(f"part {e['part']}: exists ({old['_id']}, {old['status']}) — left alone")
            created.append(old["_id"])
            continue
        rows = e["rows"]
        chunks = [{"voiceover": line, "visual": vis, "video_prompt": vis, "cast": cast, "shot": shot, "camera": cam,
                   "beat": beat, "emotion": emo, "voice": P.V[spk], "speaker": spk}
                  for spk, line, vis, cast, shot, cam, beat, emo, _clip in rows]
        clip_scenes = [i for i, r in enumerate(rows) if r[8]]
        words = sum(len(r[1].split()) for r in rows)
        target = int(round(words / WORDS_PER_SECOND / 10.0) * 10)
        used = {c for r in rows for c in r[3]}
        story = Story(book_id=BOOK_ID, channel_id=channel_id, owner_id=owner, title_hindi=e["title_hi"],
                      title_english=e["title_en"], category=category, target_seconds=target,
                      source=f"Owner production package (verbatim screenplay) — Kapila series, part {e['part']} of 5",
                      mode="clip", clip_engine="studio", clip_scenes=clip_scenes,
                      render={"art_style": "painterly_cinematic", "aspect": "16:9", "multishot": "off", "sfx": "auto",
                              "motion": "parallax", "transition": "dissolve", "finish": "cinematic"},
                      source_text=e["source"], emotional_tone="devotion, wonder, contemplation",
                      target_audience="Indian devotional viewers 12-65", estimated_length=f"{target}s",
                      status="script_ready",
                      stage=f"Owner package imported verbatim ({len(chunks)} scenes, {len(clip_scenes)} AI clips) — part {e['part']} of 5",
                      script={"chunks": chunks, "imported_verbatim": True, "title_hindi": e["title_hi"],
                              "title_english": e["title_en"], "thumbnail_text": e["thumb"], "description": e["description"]},
                      characters=[dict(c) for c in P.CHARACTERS if c["id"] in used])
        doc = story.to_mongo()
        doc.update({"autopilot": True, "autopilot_rescripted": True, "render_priority": 10 - e["part"],
                    "series": {"key": "kapila_canto3", "part": e["part"], "of": 5}})
        await db.stories.insert_one(doc)
        matched = await character_library.apply_to_story(story.id)
        created.append(story.id)
        print(f"part {e['part']}: created {story.id} — {len(chunks)} scenes, clips at {[i + 1 for i in clip_scenes]}, "
              f"~{target}s; library: {matched}")
    ep1 = await db.stories.find_one({"_id": created[0]})
    for name, desc in LOCATIONS:
        print("location subject:", await asset_needs._register("background", "story_locations", name, desc, ep1))
    print("stories:", created)


asyncio.run(main())
