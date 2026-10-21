#!/usr/bin/env python
"""Verification render for the 2026-10-21 character-consistency fixes: the same Ganesha-parikrama story from scratch
(2D anime, every scene animated), after Ganesha's re-rendered reference portrait exists. Produces after-sheets next
to the review (ops/review_20261021/after_*.jpg) and a Telegram summary of the per-scene QC. No wallet charge."""
import asyncio, datetime, json, os, subprocess, sys, time, uuid
from pathlib import Path

BACKEND = Path.home() / "apps/storyforge/backend"
sys.path.insert(0, str(BACKEND)); os.chdir(BACKEND)
import dotenv  # noqa: E402
dotenv.load_dotenv(BACKEND / ".env")
OUT = Path.home() / "apps/storyforge/ops/review_20261021"
FF, FP = str(Path.home() / "studio/bin/ffmpeg"), str(Path.home() / "studio/bin/ffprobe")
PROMPT = ("Shiva and Parvati announce a race around the universe for their sons. Kartikeya flies off on his peacock; "
          "Ganesha, with his mouse, walks three times around his parents and says they are his whole universe. "
          "Shiva and Parvati bless Ganesha as the winner. A 45-second devotional Short in Hindi.")


def log(m):
    print(f"{time.strftime('%H:%M:%S')} {m}", flush=True)


async def main():
    import httpx
    import health
    from db import db
    from auth import admin_emails
    from job_queue import enqueue
    from services.ocr import MEDIA_ROOT

    t0 = time.time()
    while not ((await db.characters.find_one({"_id": "std_ganesha"}) or {}).get("portraits") or {}).get("anime_2d"):
        if time.time() - t0 > 12 * 3600:
            log("Ganesha anime portrait never appeared — running without it")
            break
        await asyncio.sleep(120)
    log("Ganesha anime_2d portrait ready")
    token = "ver-" + uuid.uuid4().hex
    admin = await db.users.find_one({"email": next(iter(admin_emails()))})
    await db.user_sessions.insert_one({"session_token": token, "user_id": admin["user_id"], "email": admin["email"],
                                       "expires_at": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)})
    try:
        async with httpx.AsyncClient(base_url="http://127.0.0.1:8001", headers={"Authorization": f"Bearer {token}"}, timeout=120) as c:
            r = await c.post("/api/stories/create", json={
                "title": "Verify — गणेश परिक्रमा", "source_text": PROMPT, "channel_key": "vt-mythology_moral",
                "length_seconds": 45, "mode": "clip", "clip_coverage": "full", "clip_engine": "studio",
                "render": {"art_style": "anime_2d", "sfx": "auto", "transition": "dissolve", "finish": "cinematic"}})
            r.raise_for_status()
            sid = r.json()["story_id"]
    finally:
        await db.user_sessions.delete_many({"session_token": token})
    log(f"story {sid}")
    sj = await db.jobs.find_one({"ref_id": sid, "type": "script"}, sort=[("created_at", -1)])
    while (await db.jobs.find_one({"_id": sj["_id"]}))["status"] not in ("done", "failed"):
        await asyncio.sleep(20)
    await db.stories.update_one({"_id": sid}, {"$set": {"status": "rendering", "stage": "Queued", "error": ""}})
    pj = await enqueue("produce", sid, "Verify character consistency")
    while (await db.jobs.find_one({"_id": pj}))["status"] not in ("done", "failed", "cancelled"):
        await asyncio.sleep(60)
    s = await db.stories.find_one({"_id": sid})
    chunks = s["script"]["chunks"]
    frames = sorted((MEDIA_ROOT / "frames" / sid).glob("[0-9][0-9].png"))
    if frames:
        subprocess.run([FF, "-v", "error", "-y", *sum([["-i", str(f)] for f in frames], []), "-filter_complex",
                        "".join(f"[{k}]scale=-1:520[s{k}];" for k in range(len(frames))) + "".join(f"[s{k}]" for k in range(len(frames)))
                        + f"hstack={len(frames)}", str(OUT / "after_stills.jpg")])
    shots = []
    for i in range(len(chunks)):
        clip = MEDIA_ROOT / "clips" / sid / f"{i:02d}.mp4"
        if not clip.exists():
            continue
        d = float(subprocess.run([FP, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(clip)],
                                 capture_output=True, text=True).stdout or 0)
        for k, f in enumerate((0.08, 0.5, 0.9)):
            p = OUT / f"a_{i:02d}_{k}.png"
            subprocess.run([FF, "-v", "error", "-y", "-ss", f"{d * f:.2f}", "-i", str(clip), "-frames:v", "1", "-vf", "scale=-1:300", str(p)])
            shots.append(p)
    for part in range(0, len(shots), 12):
        grp = shots[part:part + 12]
        subprocess.run([FF, "-v", "error", "-y", *sum([["-i", str(p)] for p in grp], []), "-filter_complex",
                        "".join(f"[{k}]" for k in range(len(grp))) + f"hstack={len(grp)}", str(OUT / f"after_clips_{part // 12}.jpg")])
    for p in shots:
        p.unlink(missing_ok=True)
    fq = (s.get("media") or {}).get("frame_qc") or {}
    cr = (s.get("media") or {}).get("clip_report") or {}
    lines = []
    for i, ch in enumerate(chunks):
        q, c_ = fq.get(str(i)) or {}, cr.get(str(i)) or {}
        lines.append(f"{'✅' if q.get('ok', True) else '❌'} {i + 1} cast {','.join(ch.get('cast') or []) or '-'} · "
                     f"still regen {len(q.get('actions') or [])} · clip {c_.get('status', '-')} (takes {c_.get('takes', 0)})"
                     + (f" · {(q.get('issues') or [''])[0][:90]}" if not q.get("ok", True) else ""))
    text = (f"🔎 StoryForge consistency verification ({s.get('status')})\n" + "\n".join(lines)
            + f"\nSheets: ops/review_20261021/after_*.jpg · {health.PUBLIC_URL}/stories/{sid}")
    (OUT / "after_summary.txt").write_text(text + "\n")
    health.telegram(text)
    log(text)


if __name__ == "__main__":
    asyncio.run(main())
