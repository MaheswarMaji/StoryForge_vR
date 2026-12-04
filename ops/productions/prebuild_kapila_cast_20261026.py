"""Character reference pack for the Kapila series (owner package step 1: "first stabilise the characters"): draw every
new cast portrait once (services/cast_builder: one studio session, DINOv2 look-alike check, saved to the character
library in the series' art style), then re-pin all five episodes to those library portraits so each render reuses them."""
import asyncio
import sys

sys.path.insert(0, "/home/siddhesh/apps/storyforge/backend")
import dotenv  # noqa: E402

dotenv.load_dotenv("/home/siddhesh/apps/storyforge/backend/.env")
BOOK_ID = "owner-package-kapila-20261026"


async def main():
    from db import db
    from services import cast_builder, character_library
    eps = await db.stories.find({"book_id": BOOK_ID}).sort("series.part", 1).to_list(5)
    for s in eps:
        report = await cast_builder.build(s)
        print(f"part {s['series']['part']}: built {report.get('built')} reused {report.get('reused')} "
              f"look-alikes {report.get('likeness')} contrast {report.get('contrast')}", flush=True)
        for later in eps:  # the next episode must see the portraits just drawn
            await character_library.apply_to_story(later["_id"])
            later.update(await db.stories.find_one({"_id": later["_id"]}, {"characters": 1, "library_refs": 1}))
    for s in eps:
        s = await db.stories.find_one({"_id": s["_id"]}, {"library_refs": 1, "characters.id": 1, "series": 1})
        missing = [c["id"] for c in s.get("characters") or [] if c["id"] not in (s.get("library_refs") or {})]
        print(f"part {s['series']['part']}: portraits {sorted(s.get('library_refs') or {})} missing {missing}", flush=True)


asyncio.run(main())
