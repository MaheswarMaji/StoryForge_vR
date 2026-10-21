"""One autopilot tick (timer storyforge-autopilot, every 20 min). See services/autopilot.py."""
import asyncio, json, os, sys
from pathlib import Path
B = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(B)); os.chdir(B)
import dotenv  # noqa: E402
dotenv.load_dotenv(B / ".env")


async def main():
    from services import autopilot
    if len(sys.argv) > 1 and sys.argv[1] == "summary":
        print(await autopilot.summary(), flush=True)
        return
    print(json.dumps(await autopilot.tick(), default=str), flush=True)

asyncio.run(main())
