"""Owner 2026-10-24: robustness on several stories, not one video. After the Muchukunda acceptance render: deploy the
quality-record code (API restart at a safe point), record Muchukunda, then render Garuda & Hanuman and Savitri (fresh
Gemini scripts, written while Muchukunda renders) one at a time. Autopilot stays off; production stays locked except
for these stories. Each video's numbers go to Telegram via services/quality_record."""
import asyncio, subprocess, sys, time
sys.path.insert(0, "/home/siddhesh/apps/storyforge/backend")
from dotenv import load_dotenv; load_dotenv("/home/siddhesh/apps/storyforge/backend/.env")
from db import db
from job_queue import enqueue

MUCHU, GARUDA, SAVITRI = "6adaf7ab464bead55f3a145d", "6ad9b9b1a9ae410fe40e0c96", "6ad9c0de0c8c7995e152c40c"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


async def wait_jobs(sid, types):
    while await db.jobs.count_documents({"ref_id": sid, "type": {"$in": types}, "status": {"$in": ["queued", "running"]}}):
        await asyncio.sleep(60)


async def main():
    await db.settings.update_one({"key": "production_lock"}, {"$set": {"allow": [MUCHU, GARUDA, SAVITRI]}})
    for sid in (GARUDA, SAVITRI):  # fresh scripts now (Gemini, no GPU), so they are ready when the GPU is
        await db.stories.update_one({"_id": sid}, {"$set": {"status": "draft", "script": {}, "error": "",
                                                           "stage": "Acceptance: re-script (Gemini)"},
                                                  "$unset": {"hold": "", "hold_reason": "", "script_deferred_at": ""}})
        log("script job", sid, await enqueue("script", sid, "Acceptance re-script (Gemini)"))
    await wait_jobs(MUCHU, ["produce", "auto_repair"])
    log("Muchukunda finished; deploying quality-record code")
    subprocess.run(["systemctl", "--user", "restart", "storyforge-api.service"], timeout=120)
    await asyncio.sleep(45)
    from pipeline import _load_story
    from services import quality_record
    s = await _load_story(MUCHU)
    await quality_record.record(s, (s.get("media") or {}).get("quality") or {})
    for sid in (GARUDA, SAVITRI):
        await wait_jobs(sid, ["script"])
        s = await db.stories.find_one({"_id": sid}, {"status": 1, "error": 1, "title_english": 1})
        if s.get("status") != "script_ready":
            log("not rendering", sid, s.get("status"), str(s.get("error"))[:200])
            continue
        await db.stories.update_one({"_id": sid}, {"$set": {"status": "rendering", "stage": "Queued (acceptance)"}})
        log("render", sid, await enqueue("produce", sid, f"Acceptance render: {s.get('title_english') or sid}"))
        await wait_jobs(sid, ["produce", "auto_repair"])
        log("finished", sid)
    log("acceptance chain done")

asyncio.run(main())
