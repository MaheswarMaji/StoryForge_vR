"""Pause queue, restart with configured coupon, verify, and resume queue."""
import asyncio
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from db import db
from auth import admin_emails


async def main():
    session = await db.user_sessions.find_one({
        "email": {"$in": list(admin_emails())},
        "expires_at": {"$gt": datetime.now(timezone.utc)},
    })
    if not session:
        raise RuntimeError("No active administrator session")

    def request(path, body=None):
        req = urllib.request.Request(
            "http://127.0.0.1:8001/api/" + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Cookie": "session_token=" + session["session_token"],
                     "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.load(response)

    subprocess.run(["systemctl", "--user", "stop", "storyforge-activate-laxmi-coupon.service"], check=True)
    print("Pause:", request("queue/pause", {"paused": True}), flush=True)
    jobs = await db.jobs.find({"status": "running"}, {"_id": 1, "type": 1}).to_list(100)
    print("Jobs to recover:", [{"id": str(j["_id"]), "type": j["type"]} for j in jobs], flush=True)
    try:
        subprocess.run(["systemctl", "--user", "restart", "storyforge-api.service"], check=True)
        for attempt in range(60):
            try:
                state = request("settings/scheduler")
                break
            except Exception:
                time.sleep(1)
        else:
            raise RuntimeError("API did not become ready")
        assert state["queue_paused"], state
        preview = request("coupons/preview?code=Laxmi_1000&amount_inr=100")
        assert "wallet coupon" in preview.get("reason", ""), preview
        print("Live coupon loaded:", preview, flush=True)
        for j in jobs:
            row = await db.jobs.find_one({"_id": j["_id"]}, {"status": 1, "stage": 1})
            print("Recovered job:", str(j["_id"]), row, flush=True)
    finally:
        print("Resume:", request("queue/pause", {"paused": False}), flush=True)
    print("Final queue:", request("settings/scheduler"), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
