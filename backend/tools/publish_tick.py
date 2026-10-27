"""Daily upload tick (systemd timer storyforge-publish, 07:00 IST). See services/daily_publish.py."""
import asyncio, json, os, sys
from pathlib import Path
B = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(B)); os.chdir(B)
import dotenv  # noqa: E402
dotenv.load_dotenv(B / ".env")


async def main():
    from services import daily_publish
    r = await daily_publish.tick()
    print(json.dumps(r, default=str), flush=True)

asyncio.run(main())
