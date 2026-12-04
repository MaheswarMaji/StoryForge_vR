"""
Local-only timing trial for a single ~90s story: script (8b) -> voice + images
(local) -> assembled video. No Gemini/OpenAI/cloud calls of any kind.

Run ON SERVER27, from the app's repo root, with the app's venv active:

    export OLLAMA_BASE_URL=http://127.0.0.1:11434      # confirm this is already set
    export OLLAMA_MODEL=llama3.1:8b                     # TRIAL ONLY — script model
    export OLLAMA_REASONING_MODEL=deepseek-r1:32b        # editor/QA/director cap (32B)
    export STUDIO_DIRECTOR_MODEL=deepseek-r1:32b         # already the default
    export JOB_WORKERS=6                                 # not used by this script directly,
                                                          # but set it for the real queue too
    export SEGMENT_CONCURRENCY=8                         # try 4/8/12 and compare
    export THREAD_POOL_WORKERS=48
    unset GEMINI_API_KEY OPENAI_API_KEY                  # belt-and-suspenders: nothing to fall back to

    python trial_run_2.py --channel-id <existing_channel_id> --variant peacock
    python trial_run_2.py --channel-id <existing_channel_id> --variant wolf
    # or: python trial_run_2.py --story-id <existing draft/segmented story id>

What it does:
  1. Forces db.settings.media_engines to {image: "studio", video: "kenburns"} so this
     run cannot hit Gemini even if the DB was previously set to the 'gemini' default.
  2. Builds (or reuses) a minimal 90s-target story. Two variants are available:
       - peacock (default): gardener's daughter, sacred peacock, false theft accusation
       - wolf:              shepherd boy, wounded wolf cub, pack loyalty
     Both seed two fully-described characters so a smaller/weaker script model only
     has to CARRY them into character_sheet/cast, not invent them from prose — this
     is what run_script_job's validation actually requires.
  3. Runs the exact same job handlers production uses (tasks.run_script_job,
     tasks.run_produce_job) in-process — same code path, just without going through
     the HTTP/job-queue layers, so the numbers are representative.
  4. Prints a stage-by-stage timeline (from the same setp() calls the real UI
     progress bar uses) plus the total wall-clock time.

This does NOT touch the live job queue — safe to run alongside the real app.
"""
import argparse
import asyncio
import time

from db import db
from models import Story


# ──────────────────────────────────────────────────────────────────────────────
# Story variants
# ──────────────────────────────────────────────────────────────────────────────

async def _make_test_story_wolf(channel_id: str) -> str:
    story = Story(
        channel_id=channel_id,
        title_english="Trial Run Story",
        title_hindi="ट्रायल कहानी",
        category="Folk",
        setting="A quiet village at the edge of a forest",
        conflict="A young shepherd finds a wounded wolf cub and must decide whether to help it",
        twist="The wolf's pack has been watching, waiting to see what he will do",
        climax="He shields the cub from the villagers who come to kill it",
        resolution="The pack spares his flock every winter from then on",
        moral="Kindness to the powerless is repaid by the powerful",
        emotional_tone="Warm",
        target_audience="General",
        visual_style="Indian miniature painting style",
        estimated_length="90s",
        target_seconds=90,
        mode="slide",
        status="draft",
        characters=[
            {"id": "shepherd", "name": "Arjun the shepherd boy",
             "description": "A barefoot boy of about twelve, warm brown skin, tousled black hair, "
                             "wearing a faded ochre dhoti and a rough wool shawl, carrying a wooden staff"},
            {"id": "wolf_cub", "name": "the wolf cub",
             "description": "A small grey wolf pup with one white forepaw, ribs faintly visible, "
                             "amber eyes, a torn left ear"},
        ],
    )
    await db.stories.insert_one(story.to_mongo())
    return story.id


async def _make_test_story_peacock(channel_id: str) -> str:
    story = Story(
        channel_id=channel_id,
        title_english="The Peacock's Feather",
        title_hindi="मोर का पंख",
        category="Folk",
        setting="A royal garden in old Jaipur, at dawn, with marble fountains and rows of marigolds",
        conflict=("A gardener's daughter finds a fallen peacock feather and the jealous "
                  "head gardener accuses her of theft"),
        twist=("The garden's resident peacock, believed to be sacred, steps forward at the trial"),
        climax=("The peacock bows to the girl and refuses to leave her side, silencing the accuser"),
        resolution=("The king names her the new head gardener, and the peacock follows her every morning"),
        moral="Truth finds its own witness, and envy exposes itself",
        emotional_tone="Warm",
        target_audience="General",
        visual_style="Indian miniature painting style",
        estimated_length="90s",
        target_seconds=90,
        mode="slide",
        status="draft",
        characters=[
            {"id": "girl", "name": "Meera, the gardener's daughter",
             "description": "A girl of about eleven with sun-darkened skin, oiled black braids, "
                             "a faded green cotton salwar, bare feet, and a small brass watering can "
                             "she carries everywhere"},
            {"id": "peacock", "name": "the sacred peacock",
             "description": "A large male peacock with an iridescent sapphire-blue neck, a tall "
                             "delicate crest, and a long train of eye-spotted tail feathers; one "
                             "tail feather is missing, leaving a visible gap"},
        ],
    )
    await db.stories.insert_one(story.to_mongo())
    return story.id

async def _make_test_story_river(channel_id: str) -> str:
    story = Story(
        channel_id=channel_id,
        title_english="The River's Debt",
        title_hindi="नदी का कर्ज़",
        category="Folk",
        setting="A Kerala backwater village at dusk — coconut palms, a lone wooden canoe, mist "
                "drifting over black water, oil lamps on the far shore",
        conflict=("A fisherman's son is warned never to row past the third bend after dark, "
                  "but his sister is missing and he must go"),
        twist=("The river spirit he fears is not a monster but the ghost of a woman wronged "
               "by the village generations ago"),
        climax=("The boy listens to her story instead of fleeing, and promises to make "
                "amends on the village's behalf"),
        resolution=("The river calms, his sister is returned to the shore, and every year "
                    "the village lights a lamp on the water"),
        moral="Some debts are older than the people who owe them, and only being heard can settle them",
        emotional_tone="Suspenseful",
        target_audience="General",
        visual_style=("Indian folk-horror illustration, deep teal and moonlit silver palette, "
                      "misty atmospheric lighting, painterly linework"),
        estimated_length="90s",
        target_seconds=90,
        mode="slide",
        status="draft",
        characters=[
            {"id": "boy", "name": "Anand, the fisherman's son",
             "description": ("A wiry boy of about thirteen with dark brown skin, wet hair "
                             "plastered to his forehead, wearing only a soaked white mundu, "
                             "a small brass lamp in one hand")},
            {"id": "river_spirit", "name": "the woman under the water",
             "description": ("A pale, still figure with long black hair floating outward in "
                             "the water, a faded red sari, silver bangles on both wrists, "
                             "eyes that reflect moonlight but never blink")},
        ],
    )
    await db.stories.insert_one(story.to_mongo())
    return story.id

async def _make_test_story_monkey(channel_id: str) -> str:
    story = Story(
        channel_id=channel_id,
        title_english="The Monkey and the Mirror",
        title_hindi="बंदर और आईना",
        category="Moral",
        setting="A village fair at noon — colourful stalls, marigold garlands, brass trinkets, "
                "a mirror-seller's stall at the edge of the crowd",
        conflict=("A clever monkey steals a small mirror from the seller's stall and believes "
                  "another monkey is mocking him from inside it"),
        twist=("He tries to fight the mirror-monkey and shatters the glass, cutting his own paw"),
        climax=("The mirror-seller finds him bleeding and, instead of scolding, wraps the paw "
                "with a clean cloth and explains what a reflection is"),
        resolution=("The monkey returns every day with a stolen fruit as payment, until the "
                    "seller has enough to buy a new mirror"),
        moral="Anger at a reflection only wounds the one who strikes",
        emotional_tone="Warm",
        target_audience="General",
        visual_style=("Warm folk-comic illustration, mustard yellow and rust palette, soft "
                      "gouache textures, gentle linework"),
        estimated_length="90s",
        target_seconds=90,
        mode="slide",
        status="draft",
        characters=[
            {"id": "monkey", "name": "the monkey",
             "description": ("A small brown rhesus monkey with a pale face, quick amber eyes, "
                             "a scarred left ear, and long clever fingers")},
            {"id": "seller", "name": "Ramu, the mirror-seller",
             "description": ("A stocky man of about forty with a round face, a thick black "
                             "moustache, a faded orange kurta, and a cloth bag slung across "
                             "his shoulder")},
            {"id": "child", "name": "the seller's daughter",
             "description": ("A barefoot girl of about seven with two short braids, a yellow "
                             "frock, and a silver anklet on each foot")},
        ],
    )
    await db.stories.insert_one(story.to_mongo())
    return story.id


async def _make_test_story_ghost(channel_id: str) -> str:
    story = Story(
        channel_id=channel_id,
        title_english="The Last Bus Home",
        title_hindi="आख़िरी बस",
        category="Ghost",
        setting="A rain-slicked bus stop on the outskirts of a hill town at 11 PM — "
                "one flickering tube light, empty road, dense fog beyond",
        conflict=("A night-shift nurse waits for the last bus; a polite old man in a "
                  "woollen coat waits beside her and they talk about the town"),
        twist=("She notices his reflection is missing from the bus-stop window and that "
               "he knows things about her childhood she has never told anyone"),
        climax=("He asks her to deliver a letter to his daughter, who lives on her street, "
                "and she agrees — realising only as the bus arrives that he is not getting on"),
        resolution=("She delivers the letter the next morning; the daughter weeps, because "
                    "her father has been dead for eleven years"),
        moral="Some messages wait patiently for the right messenger",
        emotional_tone="Suspenseful",
        target_audience="General",
        visual_style=("Atmospheric folk-horror, cold teal and amber lamp-light, heavy fog, "
                      "painterly realism, restrained palette"),
        estimated_length="90s",
        target_seconds=90,
        mode="slide",
        status="draft",
        characters=[
            {"id": "nurse", "name": "Kavita, the night nurse",
             "description": ("A woman of about thirty with short black hair tucked behind her "
                             "ears, a plain grey coat, a canvas tote bag, tired but alert eyes")},
            {"id": "old_man", "name": "the old man in the woollen coat",
             "description": ("A stooped man of seventy-odd with white hair, a heavy charcoal "
                             "woollen coat, leather gloves, and a walking stick with a brass "
                             "handle; his shoes and coat are completely dry in the rain")},
        ],
    )
    await db.stories.insert_one(story.to_mongo())
    return story.id


async def _make_test_story_cricket(channel_id: str) -> str:
    story = Story(
        channel_id=channel_id,
        title_english="The Gully Cricket Wager",
        title_hindi="गली क्रिकेट की शर्त",
        category="Folk",
        setting="A narrow Mumbai gully in the late afternoon — painted walls, laundry lines, "
                "a chalk wicket on a tar road, kids on scooters waiting to pass",
        conflict=("Two rival gully teams wager their cricket kit on one final over; the "
                  "bowler is the smallest kid on the street and the batsman is the tallest"),
        twist=("The bowler has been quietly practising with a tennis ball for three weeks "
               "and knows exactly how the taller boy mistimes a short ball"),
        climax=("He bowls one slow, wrong-footed delivery; the batsman swings early and is "
                "clean-bowled; the whole gully erupts"),
        resolution=("The losing team's captain hands over the kit and then asks to be taught "
                    "the delivery; both teams end up playing together every evening"),
        moral="Skill chooses the winner, but humility chooses the friends",
        emotional_tone="Uplifting",
        target_audience="General",
        visual_style=("Vibrant slice-of-life Indian illustration, saturated late-afternoon "
                      "golden-hour palette, energetic compositions, warm shadows"),
        estimated_length="90s",
        target_seconds=90,
        mode="slide",
        status="draft",
        characters=[
            {"id": "bowler", "name": "Chhotu, the smallest bowler",
             "description": ("A wiry boy of about eleven, dark brown skin, close-cropped hair, "
                             "a bright blue t-shirt two sizes too big, shorts, and scuffed "
                             "white sneakers")},
            {"id": "batsman", "name": "Vikram, the tallest batsman",
             "description": ("A lanky boy of about fourteen, light brown skin, hair swept back, "
                             "a white sports jersey with red trim, long cricket pads, and a "
                             "wooden bat with a green grip")},
            {"id": "captain", "name": "Rohit, the losing captain",
             "description": ("A broad-shouldered boy of about thirteen, dark brown skin, a "
                             "faded yellow t-shirt, a wristband on his right arm, and a "
                             "knitted cap pushed back on his head")},
            {"id": "crowd", "name": "the gully crowd",
             "description": ("Eight to ten kids of mixed ages sitting on scooters, low walls "
                             "and the doorsteps of the gully, wearing everyday cotton clothes "
                             "in bright colours, some with cricket bats across their knees")},
        ],
    )
    await db.stories.insert_one(story.to_mongo())
    return story.id


async def _make_test_story_flood(channel_id: str) -> str:
    story = Story(
        channel_id=channel_id,
        title_english="The Boy Who Read the River",
        title_hindi="नदी को पढ़ने वाला लड़का",
        category="Moral",
        setting="A low-lying village on a wide north-Indian river plain in late monsoon — "
                "mud embankments, half-submerged fields, tin-roofed houses, grey sky",
        conflict=("The village headman dismisses a twelve-year-old's warning that the river "
                  "is rising faster than usual; the boy's own family laughs at him"),
        twist=("The boy's father, who works the ferry, quietly checks the boy's readings "
               "against his own memory and recognises the pattern from a flood twenty "
               "years ago"),
        climax=("Father and son wake the village before dawn; by the time the embankment "
                "breaches, every family has moved to the school building on higher ground"),
        resolution=("The headman apologises; the boy is given a small brass gauge and told "
                    "to keep reading the river for the village from now on"),
        moral="Listening to the young is the cheapest defence against an old danger",
        emotional_tone="Devotional",
        target_audience="General",
        visual_style=("Restrained documentary illustration, muted indigo and earth-brown "
                      "palette, soft grey light, finely observed detail"),
        estimated_length="90s",
        target_seconds=90,
        mode="slide",
        status="draft",
        characters=[
            {"id": "boy", "name": "Deepak, the boy who reads the river",
             "description": ("A boy of about twelve, dark brown skin, short wet hair, a faded "
                             "olive school shirt, rolled-up grey shorts, barefoot, carrying a "
                             "small hand-made bamboo measuring stick")},
            {"id": "father", "name": "Suresh, the ferryman",
             "description": ("A lean man of about forty-five, weathered brown skin, a grey "
                             "moustache, a white cotton vest under an open blue shirt, a "
                             "coiled rope over one shoulder")},
        ],
    )
    await db.stories.insert_one(story.to_mongo())
    return story.id
async def _make_test_story_metro(channel_id: str) -> str:
    story = Story(
        channel_id=channel_id,
        title_english="The Metro Diarist",
        title_hindi="मेट्रो की डायरी",
        category="Folk",
        setting=("Delhi Metro Yellow Line, evening rush hour — Rajiv Chowk platform, "
                 "a half-empty coach at the far end of the train, blue hour through "
                 "the station skylights, monsoon rain streaking the train windows"),
        conflict=("Rhea, a young architect commuting home, finds a battered cloth-bound "
                  "notebook on the seat opposite hers and reads the first page despite "
                  "knowing she shouldn't"),
        twist=("The notebook is a set of letters addressed to someone who has not "
               "written back in three years — a brother who died in a road accident, "
               "and the writer cannot stop writing to him"),
        climax=("Rhea spots the handwriting on a small flyer at the next station "
                "advertising hand-bound journals, and follows it to a stall at the "
                "same platform where the diary was found"),
        resolution=("She does not return the notebook. She writes a reply on the last "
                    "page and leaves it on the same empty seat the following evening, "
                    "so the writer will find it the way she did"),
        moral="The things we lose are sometimes the things we were meant to give",
        emotional_tone="Warm",
        target_audience="General",
        visual_style=(
            "cinematic contemporary Indian photography, modern urban realism, "
            "natural and sodium-vapour light, realistic metro interiors, "
            "photorealistic detail"
        ),
        estimated_length="90s",
        target_seconds=90,
        mode="slide",
        status="draft",
        characters=[
            {"id": "rhea", "name": "Rhea, the architect",
             "description": ("A young woman of about twenty-six with shoulder-length "
                             "wavy black hair, light olive skin, wearing a navy wool "
                             "overcoat over a cream sweater, wire-rimmed glasses, and "
                             "a brown leather satchel across her shoulder")},
            {"id": "aryan", "name": "Aryan, the paper-journal seller",
             "description": ("A young man of about twenty-eight with close-cropped hair, "
                             "a light beard, warm brown skin, wearing a mustard-yellow "
                             "handloom kurta over dark jeans, a canvas apron with "
                             "hand-stitched pockets, and a cloth bag of hand-bound "
                             "paper journals slung across his chest")},
        ],
    )
    await db.stories.insert_one(story.to_mongo())
    return story.id

_VARIANTS = {
    "wolf":    _make_test_story_wolf,
    "peacock": _make_test_story_peacock,
    "river":   _make_test_story_river,
    "monkey":  _make_test_story_monkey,
    "ghost":   _make_test_story_ghost,
    "cricket": _make_test_story_cricket,
    "flood":   _make_test_story_flood,
    "metro":   _make_test_story_metro,
}
# ──────────────────────────────────────────────────────────────────────────────
# Harness
# ──────────────────────────────────────────────────────────────────────────────

async def _force_local_engines():
    await db.settings.update_one(
        {"key": "media_engines"},
        {"$set": {"values.image": "studio", "values.video": "kenburns"}},
        upsert=True,
    )


def _timeline_recorder():
    events = []
    t0 = time.monotonic()

    async def setp(progress, stage):
        events.append((time.monotonic() - t0, progress, stage))
        print(f"  [{time.monotonic() - t0:7.1f}s] {progress:>3}%  {stage}", flush=True)

    return setp, events


def _summarize_stages(events):
    """Collapse the raw setp() stream into per-stage wall-clock deltas."""
    if not events:
        return []
    stages = []
    cur_start, cur_progress, cur_label = events[0][0], events[0][1], events[0][2]
    for ts, prog, label in events[1:]:
        stages.append((cur_start, ts, cur_progress, cur_label))
        cur_start, cur_progress, cur_label = ts, prog, label
    # last event: no following timestamp, so leave it open — caller passes the end time
    stages.append((cur_start, None, cur_progress, cur_label))
    return stages


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel-id", help="existing channel _id to attach the test story to")
    ap.add_argument("--story-id", help="reuse an existing draft/segmented story instead of creating one")
    ap.add_argument("--variant", choices=sorted(_VARIANTS.keys()), default="peacock",
                    help="which seeded story to build when --story-id is not given (default: peacock)")
    ap.add_argument("--channel-key", help="use a channel with this key instead of the default")
    args = ap.parse_args()

    await _force_local_engines()
    print("[trial] media_engines forced to image=studio, video=kenburns (no cloud calls)", flush=True)

    if args.story_id:
        story_id = args.story_id
        print(f"[trial] reusing story {story_id}", flush=True)
    else:
        channel_id = None
        if getattr(args, "channel_key", None):
            ch = await db.channels.find_one({"key": args.channel_key})
            if not ch:
                raise SystemExit(f"channel key '{args.channel_key}' not found")
            channel_id = ch["_id"]
            print(f"[trial] using channel {args.channel_key} ({channel_id})", flush=True)
        elif args.channel_id:
            channel_id = args.channel_id
        else:
            ch = await db.channels.find_one({})
            if not ch:
                raise SystemExit("No channel found — pass --channel-id or seed a channel first.")
            channel_id = ch["_id"]
        story_id = await _VARIANTS[args.variant](channel_id)
        print(f"[trial] created story {story_id} (variant={args.variant})", flush=True)

    import tasks as tasks_mod
    tasks_mod.register_all()

    # job_queue.py::_execute_job normally sets these two context vars before calling
    # a handler. Calling handlers directly (as this script does) skips that — which is
    # invisible for script gen / editor pass (they take `story` as a plain argument),
    # but studio_local.generate_image() pulls story_id out of generation_context
    # instead, so without this it silently resolves to story_id="" -> story={} ->
    # "Supply 1..24 scenes" even though the real story has 12 perfectly good chunks.
    from services.generation import generation_context
    from services import keys as _keys

    async def _job_context(job_id: str):
        owner_id = await _keys.system_owner_id()
        owner_vals = await _keys.load_for_owner(owner_id)
        ctx_token = generation_context.set({"story_id": story_id, "job_id": job_id})
        keys_token = _keys.set_active(owner_vals)
        return ctx_token, keys_token

    def _reset_job_context(tokens):
        ctx_token, keys_token = tokens
        generation_context.reset(ctx_token)
        _keys.reset(keys_token)

    total_t0 = time.monotonic()

    # ── Stage 1: script generation (OLLAMA_MODEL — set to llama3.1:8b for this trial) ──
    print("\n[trial] === script generation ===", flush=True)
    setp, script_events = _timeline_recorder()
    script_t0 = time.monotonic()
    tokens = await _job_context("trial-script")
    try:
        await tasks_mod.run_script_job({"_id": "trial-script", "ref_id": story_id}, setp)
    except Exception as exc:
        print(f"\n[trial] script job failed: {exc}", flush=True)
        print("[trial] dumping raw model output for inspection...\n", flush=True)
        from services import agents
        story = await db.stories.find_one({"_id": story_id})
        channel = await db.channels.find_one({"_id": story["channel_id"]})
        raw, _cost = await agents.write_script(story, channel or {}, story.get("target_seconds", 90))
        import json as _json
        print(_json.dumps(raw, indent=2, ensure_ascii=False), flush=True)
        raise
    finally:
        _reset_job_context(tokens)
    script_elapsed = time.monotonic() - script_t0
    print(f"[trial] script generation: {script_elapsed:.1f}s", flush=True)

    # ── Stage 2: produce (editor pass, character sheet, voice+images per segment, ──
    # ──           assembly, QA, metadata, thumbnail) — all local ─────────────────
    print("\n[trial] === produce (voice + images + assembly) ===", flush=True)
    setp, produce_events = _timeline_recorder()
    produce_t0 = time.monotonic()
    tokens = await _job_context("trial-produce")
    try:
        await tasks_mod.run_produce_job({"_id": "trial-produce", "ref_id": story_id}, setp)
    finally:
        _reset_job_context(tokens)
    produce_elapsed = time.monotonic() - produce_t0
    print(f"[trial] produce: {produce_elapsed:.1f}s", flush=True)

    total_elapsed = time.monotonic() - total_t0
    story = await db.stories.find_one({"_id": story_id})
    chunks = ((story.get("script") or {}).get("chunks") or [])

    # ── Per-stage breakdown ─────────────────────────────────────────────────────
    print("\n[trial] ---- script stage breakdown ----")
    for start, end, prog, label in _summarize_stages(script_events):
        dur = (end - start) if end is not None else None
        if dur is None:
            print(f"    {prog:>3}%  {label}  (open)")
        else:
            print(f"    {prog:>3}%  {label}  {dur:6.1f}s")

    print("\n[trial] ---- produce stage breakdown ----")
    for start, end, prog, label in _summarize_stages(produce_events):
        dur = (end - start) if end is not None else None
        if dur is None:
            print(f"    {prog:>3}%  {label}  (open)")
        else:
            print(f"    {prog:>3}%  {label}  {dur:6.1f}s")

    print("\n[trial] ================= SUMMARY =================")
    print(f"  story_id:            {story_id}")
    print(f"  variant:             {args.variant}")
    print(f"  segments:            {len(chunks)}")
    print(f"  script generation:   {script_elapsed:6.1f}s")
    print(f"  produce (render):    {produce_elapsed:6.1f}s")
    print(f"  TOTAL:               {total_elapsed:6.1f}s")
    print(f"  status:              {story.get('status')}")
    print(f"  final video:         {(story.get('media') or {}).get('final')}")
    print("==============================================\n")


if __name__ == "__main__":
    asyncio.run(main())
