"""Activate the configured coupon after the render queue is idle."""
import asyncio
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from db import db


async def main():
    while await db.jobs.count_documents({"status": {"$in": ["queued", "running"]}}):
        await asyncio.sleep(15)
    subprocess.run(["systemctl", "--user", "restart", "storyforge-api.service"], check=True)
    subprocess.run(["systemctl", "--user", "is-active", "storyforge-api.service"], check=True)


if __name__ == "__main__":
    asyncio.run(main())
