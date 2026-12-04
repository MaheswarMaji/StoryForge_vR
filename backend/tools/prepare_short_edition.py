"""Run one eligible Shorts review edit under the same per-story lock used by the job queue."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.full_story_short import prepare
from db import db  # loads the production environment before acquiring the story lock
from services.story_lock import StoryBusy, mutation_lock


async def main(story_id):
    async def progress(_percent, message):
        print(message, flush=True)

    try:
        with mutation_lock(story_id):
            if await db.settings.find_one({"key": "full_story_shorts", "isolated_cpu": True}):
                await prepare({"ref_id": story_id}, progress)
    except StoryBusy:
        # The normal review scan picks it up after the current edit or render completes.
        return


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
