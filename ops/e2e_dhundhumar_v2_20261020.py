#!/usr/bin/env python
"""End-to-end production test from scratch (owner request 2026-10-20): "Dhundhumar" written by StoryForge's AI from a
prompt, every scene animated (clip mode, full coverage, local studio 14B), through the live server's job queue.

The story is created through the real API route (in-process, temporary admin session, deleted afterwards), then made
ownerless so no wallet is charged. Every stage is timed from the story's own stage messages. Report:
ops/e2e_dhundhumar_v2_report.md (+ e2e_dhundhumar_v2_frames.jpg, e2e_dhundhumar_v2_scenes.jpg). Log: ~/logs/e2e_dhundhumar_v2.log
"""
import asyncio, datetime, json, os, subprocess, sys, time, uuid
from pathlib import Path

BACKEND = Path.home() / "apps/storyforge/backend"
sys.path.insert(0, str(BACKEND)); os.chdir(BACKEND)
import dotenv  # noqa: E402
dotenv.load_dotenv(BACKEND / ".env")
OPS = Path.home() / "apps/storyforge/ops"
FF, FP = str(Path.home() / "studio/bin/ffmpeg"), str(Path.home() / "studio/bin/ffprobe")
PROMPT = ("Dhundhumar: the Puranic legend of King Kuvalashva of the Ikshvaku line. The sage Uttanka's hermitage near the "
          "desert of Ujjalaka is tormented by the demon Dhundhu, son of Madhu and Kaitabha, who sleeps beneath the sand and "
          "makes the earth shake and breathe fire and smoke once a year. Uttanka asks King Brihadashva for help; his son "
          "Kuvalashva goes with his many sons, digs into the sand, and after a fierce battle in which Dhundhu's fire kills "
          "most of the princes, Kuvalashva, empowered by Vishnu's energy, quenches the fire and slays Dhundhu. He is "
          "honoured as Dhundhumara. Make it a gripping 90-second devotional Short in Hindi with a clear hook, the "
          "sacrifice of the princes, the climax, and the lesson that courage with divine grace overcomes hidden evil.")
lines, stages = [], []


def log(m):
    m = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {m}"; print(m, flush=True); lines.append(m)


async def create_story() -> str:
    import httpx
    import server
    from db import db
    from auth import admin_emails
    token = "e2e-" + uuid.uuid4().hex
    admin = await db.users.find_one({"email": next(iter(admin_emails()))})
    await db.user_sessions.insert_one({"session_token": token, "user_id": admin["user_id"], "email": admin["email"],
                                       "expires_at": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=10)})
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://t",
                                     headers={"Authorization": f"Bearer {token}"}, timeout=120) as c:
            r = await c.post("/api/stories/create", json={
                "title": "Dhundhumar — धुंधुमार", "source_text": PROMPT, "channel_key": "vt-mythology_moral", "length_seconds": 90,
                "mode": "clip", "clip_coverage": "full", "clip_engine": "studio", "render": {"art_style": "painterly_cinematic", "sfx": "auto", "transition": "dissolve", "finish": "cinematic"}})
            r.raise_for_status()
            data = r.json()
    finally:
        await db.user_sessions.delete_many({"session_token": token})
    sid = data["story_id"]
    await db.stories.update_one({"_id": sid}, {"$set": {"owner_id": ""}})  # test: no wallet charge
    log(f"created story {sid} via POST /api/stories/create (script job {data.get('job_id')})")
    return sid


async def follow(db, sid, job_id, label, timeout_h=6) -> dict:
    t0, last = time.time(), ""
    while True:
        j = await db.jobs.find_one({"_id": job_id}) if job_id else None
        s = await db.stories.find_one({"_id": sid}, {"status": 1, "stage": 1})
        cur = s.get("stage") or s.get("status")
        if cur != last:
            stages.append((time.time(), label, cur)); log(f"{label}: {s.get('status')} · {cur}"); last = cur
        if j and j["status"] in ("done", "failed", "cancelled"):
            return j
        if not job_id and s.get("status") not in ("scripting", "rendering"):
            return {"status": s.get("status")}
        if time.time() - t0 > timeout_h * 3600:
            return {"status": "timeout"}
        await asyncio.sleep(20)


async def main():
    from db import db
    from job_queue import enqueue
    from services.ocr import MEDIA_ROOT
    t_start = time.time()
    sid = await create_story()
    sj = await db.jobs.find_one({"ref_id": sid, "type": {"$in": ["script", "script_segment"]}}, sort=[("created_at", -1)])
    t1 = time.time()
    j = await follow(db, sid, sj["_id"] if sj else None, "script")
    t_script = time.time() - t1
    log(f"script stage finished: {j.get('status')} {j.get('error', '')[:300]} ({t_script / 60:.1f} min)")
    s = await db.stories.find_one({"_id": sid})
    if s.get("status") != "script_ready":
        log(f"stopping: story status {s.get('status')} — {s.get('error', '')[:400]}")
    else:
        await db.stories.update_one({"_id": sid}, {"$set": {"status": "rendering", "stage": "Queued", "error": ""}})
        pj = await enqueue("produce", sid, "E2E Dhundhumar (full clips)")
        t2 = time.time()
        j = await follow(db, sid, pj, "produce", timeout_h=12)
        log(f"produce finished: {j.get('status')} {str(j.get('error', ''))[:400]} ({(time.time() - t2) / 60:.1f} min)")

    # ---------- evidence ----------
    s = await db.stories.find_one({"_id": sid})
    m = s.get("media") or {}
    chunks = (s.get("script") or {}).get("chunks") or []
    final = MEDIA_ROOT / "final" / f"{sid}.mp4"
    report = {"story_id": sid, "status": s.get("status"), "stage": s.get("stage"), "error": s.get("error", ""),
              "total_min": round((time.time() - t_start) / 60, 1), "scenes": len(chunks),
              "characters": [{"name": c.get("name"), "description": c.get("description", "")[:300]} for c in s.get("characters", [])],
              "editor": (s.get("script") or {}).get("editor", {}), "viral": (s.get("script") or {}).get("viral_score", {}),
              "qa": s.get("qa", {}), "metadata": s.get("metadata", {}), "music": m.get("music"),
              "duration": m.get("duration_sec"), "frame_qc": m.get("frame_qc", {}), "clip_report": m.get("clip_report", {}),
              "cost": s.get("cost", {}), "stages": [(round(t - t_start), l, st) for t, l, st in stages]}
    (OPS / "e2e_dhundhumar_v2_data.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    if final.exists():
        dur = float(subprocess.run([FP, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(final)],
                                   capture_output=True, text=True).stdout or 0)
        shots = []
        for n in range(10):
            p = OPS / f"_e{n}.jpg"
            subprocess.run([FF, "-v", "error", "-y", "-ss", f"{dur * (n + 0.5) / 10:.2f}", "-i", str(final), "-frames:v", "1",
                            "-vf", "scale=-1:480", str(p)], check=True); shots.append(p)
        subprocess.run([FF, "-v", "error", "-y", *sum([["-i", str(p)] for p in shots], []), "-filter_complex",
                        "".join(f"[{i}:v]" for i in range(10)) + "hstack=10", str(OPS / "e2e_dhundhumar_v2_frames.jpg")], check=True)
        for p in shots: p.unlink()
    frames = sorted((MEDIA_ROOT / "frames" / sid).glob("[0-9][0-9].png"))
    if frames:
        subprocess.run([FF, "-v", "error", "-y", *sum([["-i", str(p)] for p in frames], []), "-filter_complex",
                        "".join(f"[{i}:v]scale=-1:420[v{i}];" for i in range(len(frames))) + "".join(f"[v{i}]" for i in range(len(frames)))
                        + f"hstack={len(frames)}", str(OPS / "e2e_dhundhumar_v2_scenes.jpg")], check=True)
    qc = report["frame_qc"]; cr = report["clip_report"]
    (OPS / "e2e_dhundhumar_v2_report.md").write_text("\n".join([
        "# End-to-end test v2 — Dhundhumar after the review fixes (painterly cinematic, synced motion, Devanagari)", "",
        f"- Story `{sid}` · result **{report['status']}** — {report['stage']}",
        f"- Total {report['total_min']} min · {report['scenes']} scenes · video {report['duration']} s · music {(report['music'] or {}).get('title')}",
        f"- QA score {report['qa'].get('score')} · viral {report['viral'].get('total')} · fact-check ok {report['editor'].get('factual_ok')}",
        f"- Video `{final}` · frames `ops/e2e_dhundhumar_v2_frames.jpg` · scene stills `ops/e2e_dhundhumar_v2_scenes.jpg` · data `ops/e2e_dhundhumar_v2_data.json`",
        "", "## Scenes",
        *[f"- {i + 1}: QC {'PASS' if (qc.get(str(i)) or {}).get('ok', True) else 'FAIL'} (regen {(qc.get(str(i)) or {}).get('attempts', 0)})"
          f" · clip {(cr.get(str(i)) or {}).get('status', '—')} (takes {(cr.get(str(i)) or {}).get('takes', 0)})"
          f" · {str(c.get('voiceover', ''))[:70]}" for i, c in enumerate(chunks)],
        "", "## Log", "```", *lines, "```"]) + "\n")
    log("report written")


if __name__ == "__main__":
    asyncio.run(main())
