"""One tick of the idle-time asset generator (systemd timer storyforge-assets, every 5 min). See services/assets.py."""
import asyncio, json, os, sys
from pathlib import Path
B = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(B)); os.chdir(B)
import dotenv  # noqa: E402
dotenv.load_dotenv(B / ".env")


async def main():
    from services import assets
    r = await assets.tick()
    print(json.dumps(r), flush=True)

asyncio.run(main())
