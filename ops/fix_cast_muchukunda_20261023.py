"""After the owner-package render ends: correct the cast of shots that name Muchukunda only by title ("the sleeping /
kneeling king") and redraw just those scenes (still + frame checks + clip where planned). Run by a systemd one-shot."""
import asyncio
import sys
import time

sys.path.insert(0, "/home/siddhesh/apps/storyforge/backend")
from db import db  # noqa: E402
from job_queue import enqueue  # noqa: E402
from services import scene_direction as sd  # noqa: E402

SID = "6adaf7ab464bead55f3a145d"


async def main():
    s = await db.stories.find_one({"_id": SID})
    if not (s.get("media") or {}).get("final"):
        print(f"render did not finish (status {s.get('status')}); not fixing", flush=True)
        return
    chunks = s["script"]["chunks"]
    changed = sd.reconcile_cast(s, chunks)
    await db.stories.update_one({"_id": SID}, {"$set": {"script.chunks": chunks}})
    print("cast corrected for scenes", [i + 1 for i in changed], flush=True)
    for i in changed:
        jid = await enqueue("segment_fix", SID, f"Cast fix (title named the king) · segment {i + 1}",
                            payload={"index": i, "kind": "visual", "notes": "", "edit": {}})
        print(f"scene {i + 1}: job {jid}", flush=True)
        while True:
            j = await db.jobs.find_one({"_id": jid}, {"status": 1, "error": 1})
            if j and j["status"] not in ("queued", "running"):
                print(f"scene {i + 1}: {j['status']} {str(j.get('error') or '')[:200]}", flush=True)
                break
            await asyncio.sleep(30)


asyncio.run(main())
