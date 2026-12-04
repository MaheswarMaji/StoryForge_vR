"""Owner 2026-10-26: Lord Kapila clean-shaven; Lord Kapila and Baby Kapila with the white U-shaped Vaishnava tilak (urdhva
pundra) as of Lord Vishnu's lineage; Lord Kapila, Devahuti and the baby with fair (slightly whitish) skin. Re-draws the
three library portraits (old ones kept as *_before_tilak_20261026.png), updates the library descriptions the scene
drawings use, re-pins all five parts and re-runs the DINOv2 look-alike check on the series cast."""
import asyncio, shutil, sys
sys.path.insert(0, "/home/siddhesh/apps/storyforge/backend")
import dotenv  # noqa: E402
dotenv.load_dotenv("/home/siddhesh/apps/storyforge/backend/.env")
OWNER = "user_ed1e654ced34"
DESC = {
 "Lord Kapila": "Lord Kapila: young divine sage about 24, clean-shaven face with no beard and no moustache, calm radiant face, large steady dark eyes, gentle slight smile, a white U-shaped Vaishnava tilak (urdhva pundra) on the forehead, fair light skin, long dark wavy black hair falling to the shoulders, simple pale-yellow and soft ochre sage robes, a very subtle golden halo, no crown, no jewellery, two arms, composed meditative posture",
 "Devahuti": "Devahuti: young Indian princess about 22, oval face, large expressive dark-brown eyes, fair light skin, graceful natural features, long thick black hair in a traditional braid, modest cream silk sari with muted rose-red and gold borders, small gold earrings, a delicate gold necklace, thin bangles, calm dignified expression",
 "Baby Kapila": "Baby Kapila: newborn baby boy a few days old, fair light skin, a small white U-shaped Vaishnava tilak on the forehead, swaddled in soft pale-yellow cloth, peaceful face, realistic newborn proportions, a very subtle warm golden glow, two arms, no ornaments",
}
BABY = ("{style}. Character reference portrait of Baby Kapila: a newborn baby boy only a few days old with fair light skin and a "
        "small white U-shaped Vaishnava tilak on his forehead, lying peacefully on his back swaddled in soft pale-yellow cloth on a "
        "plain light neutral background, seen from slightly above, face clearly visible with softly open dark eyes, tiny hands near "
        "his chin, realistic newborn proportions, a very subtle warm golden glow, exactly one baby, no other people, no ornaments, no text.")


async def main():
    from pathlib import Path
    from db import db
    from services import assets, character_library, likeness, render_opts
    from services.cast_builder import PORTRAIT
    style = render_opts.art_style({"render": {"art_style": "painterly_cinematic"}}, {})
    items, libs = [], {}
    for name, desc in DESC.items():
        lib = await db.characters.find_one({"name": name, "owner_id": OWNER})
        libs[name] = lib
        baby = name == "Baby Kapila"
        items.append({"id": f"{lib['_id']}_v3", "width": 1024 if baby else 768, "height": 1024 if baby else 1344, "seed": 20261027,
                      "prompt": BABY.format(style=style) if baby else PORTRAIT.format(style=style, name=name, desc=desc)})
    out = await assets.render_now("kapila_series", items)
    for (name, desc), it in zip(DESC.items(), items):
        lib, new = libs[name], out.get(it["id"])
        if not new:
            print("NOT RENDERED:", name, flush=True)
            continue
        old = (lib.get("portraits") or {}).get("painterly_cinematic")
        dest = Path(old) if old else character_library._dir(OWNER) / f"{lib['_id']}_painterly_cinematic.png"
        if dest.exists():
            shutil.copy2(dest, str(dest).replace(".png", "_before_tilak_20261026.png"))
        shutil.copyfile(new, dest)
        await db.characters.update_one({"_id": lib["_id"]}, {"$set": {"description": desc, "portraits.painterly_cinematic": str(dest)}})
        print("updated:", name, dest, flush=True)
    eps = await db.stories.find({"book_id": "owner-package-kapila-20261026"}).sort("series.part", 1).to_list(5)
    refs = {}
    for s in eps:
        await character_library.apply_to_story(s["_id"])
        refs.update((await db.stories.find_one({"_id": s["_id"]}, {"library_refs": 1}))["library_refs"])
    pairs = await asyncio.to_thread(likeness.confusable, {k: v for k, v in refs.items() if k != "baby_kapila"})
    print("look-alike pairs over the limit:", pairs, flush=True)
    print("refs:", {k: refs[k] for k in ("kapila", "baby_kapila", "devahuti")}, flush=True)


asyncio.run(main())
