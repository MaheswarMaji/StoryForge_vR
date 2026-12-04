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

    python trial_run.py --channel-id <existing_channel_id>
    # or: python trial_run.py --story-id <existing draft/segmented story id>

What it does:
  1. Forces db.settings.media_engines to {image: "studio", video: "kenburns"} so this
     run cannot hit Gemini even if the DB was previously set to the 'gemini' default.
  2. Builds (or reuses) a minimal 90s-target story.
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


async def _force_local_engines():
    await db.settings.update_one(
        {"key": "media_engines"},
        {"$set": {"values.image": "studio", "values.video": "kenburns"}},
        upsert=True,
    )


async def _make_test_story(channel_id: str) -> str:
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
        # Seed structured characters so a smaller/weaker script model only has to
        # CARRY these through into character_sheet/cast, not invent them from prose —
        # this is what run_script_job's validation actually requires.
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


def _timeline_recorder():
    events = []
    t0 = time.monotonic()

    async def setp(progress, stage):
        events.append((time.monotonic() - t0, progress, stage))
        print(f"  [{time.monotonic() - t0:7.1f}s] {progress:>3}%  {stage}", flush=True)

    return setp, events


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel-id", help="existing channel _id to attach the test story to")
    ap.add_argument("--story-id", help="reuse an existing draft/segmented story instead of creating one")
    args = ap.parse_args()

    await _force_local_engines()
    print("[trial] media_engines forced to image=studio, video=kenburns (no cloud calls)", flush=True)

    if args.story_id:
        story_id = args.story_id
        print(f"[trial] reusing story {story_id}", flush=True)
    else:
        if not args.channel_id:
            ch = await db.channels.find_one({})
            if not ch:
                raise SystemExit("No channel found — pass --channel-id or seed a channel first.")
            channel_id = ch["_id"]
        else:
            channel_id = args.channel_id
        story_id = await _make_test_story(channel_id)
        print(f"[trial] created story {story_id}", flush=True)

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
    print("\n[trial] ================= SUMMARY =================")
    print(f"  story_id:            {story_id}")
    print(f"  segments:            {len(chunks)}")
    print(f"  script generation:   {script_elapsed:6.1f}s")
    print(f"  produce (render):    {produce_elapsed:6.1f}s")
    print(f"  TOTAL:               {total_elapsed:6.1f}s")
    print(f"  status:               {story.get('status')}")
    print(f"  final video:          {(story.get('media') or {}).get('final')}")
    print("==============================================\n")


if __name__ == "__main__":
    asyncio.run(main())
