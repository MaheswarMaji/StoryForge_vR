#!/usr/bin/env python
"""30-second clip-mode test (owner request 2026-10-19), run as a systemd user unit so it survives the session.

Story: scenes 8-11 of "Ganesha & Kartikeya" (two of them have the known Shiva-with-a-trunk error), all four scenes
animated with Wan2.2-I2V-A14B, vision-written motion, character QC gate on images and clips. Produced through the
normal job queue on the live server (ownerless copy: no tokens charged). Report: ops/test30s_report.md
"""
import asyncio, json, os, shutil, subprocess, sys, time
from pathlib import Path

BACKEND = Path.home() / "apps/storyforge/backend"
sys.path.insert(0, str(BACKEND)); os.chdir(BACKEND)
import dotenv  # noqa: E402
dotenv.load_dotenv(BACKEND / ".env")

SRC, SID = "6ab7dc3e556313dcc99925e1", "test30s00000000000000001"
SCENES = [7, 8, 9, 10]
OPS = Path.home() / "apps/storyforge/ops"
REPORT = OPS / "test30s_report.md"
lines = []


def log(m):
    m = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {m}"; print(m, flush=True); lines.append(m)


async def main():
    from db import db
    from job_queue import enqueue
    from services.ocr import MEDIA_ROOT

    src = await db.stories.find_one({"_id": SRC})
    s = json.loads(json.dumps(src, default=str))
    s.update(_id=SID, owner_id="", title_english="30s TEST — Wan2.2-14B + character QC", title_hindi="30s TEST",
             mode="clip", clip_coverage="full", clip_engine="studio", clip_scenes=[], target_seconds=30,
             render={"captions": "karaoke"}, render_state={}, media={}, status="rendering", stage="Queued",
             error="", improvements=[], variants={}, qa={}, metadata={})
    s["script"]["chunks"] = [s["script"]["chunks"][i] for i in SCENES]
    s["script"]["imported_verbatim"] = True   # keep the supplied visuals: no editor rewrite
    for k in ("created_at", "updated_at"):
        s.pop(k, None)
    await db.stories.delete_one({"_id": SID}); await db.stories.insert_one(s)
    for sub in ("audio", "clips", "frames"):
        shutil.rmtree(MEDIA_ROOT / sub / SID, ignore_errors=True)
    (MEDIA_ROOT / "frames" / SID).mkdir(parents=True)
    for n, i in enumerate(SCENES):
        shutil.copy(MEDIA_ROOT / "frames" / SRC / f"{i:02d}.png", MEDIA_ROOT / "frames" / SID / f"{n:02d}.png")
    shutil.copy(MEDIA_ROOT / "char" / f"{SRC}.png", MEDIA_ROOT / "char" / f"{SID}.png")
    job_id = await enqueue("produce", SID, "30s TEST: 14B clips + character QC")
    log(f"story {SID} queued as job {job_id} (scenes {[i + 1 for i in SCENES]} of the original)")

    t0, last = time.time(), ""
    while True:
        j = await db.jobs.find_one({"_id": job_id})
        st = await db.stories.find_one({"_id": SID}, {"stage": 1, "status": 1})
        cur = f"{j['status']} · {st.get('stage', '')}"
        if cur != last:
            log(cur); last = cur
        if j["status"] in ("done", "failed", "cancelled"):
            break
        if time.time() - t0 > 6 * 3600:
            log("timeout after 6 h"); break
        await asyncio.sleep(30)

    story = await db.stories.find_one({"_id": SID})
    media = story.get("media") or {}
    final = MEDIA_ROOT / "final" / f"{SID}.mp4"
    sheet = OPS / "test30s_frames.jpg"
    if final.exists():
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(final)],
                                   capture_output=True, text=True).stdout or 0)
        shots = []
        for n in range(8):
            p = OPS / f"_f{n}.jpg"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{dur * (n + 0.5) / 8:.2f}", "-i", str(final), "-frames:v", "1",
                            "-vf", "scale=-1:480", str(p)], check=True)
            shots.append(p)
        subprocess.run(["ffmpeg", "-v", "error", "-y", *sum([["-i", str(p)] for p in shots], []), "-filter_complex",
                        "".join(f"[{i}:v]" for i in range(8)) + "hstack=8", str(sheet)], check=True)
        for p in shots:
            p.unlink()
    qc = media.get("frame_qc") or {}
    clips = media.get("clip_report") or {}
    REPORT.write_text("\n".join([
        "# 30-second clip test — Wan2.2-14B + character QC", "",
        f"- Result: **{story.get('status')}** — {story.get('stage')}",
        f"- Video: `{final}` ({media.get('duration_sec')} s) · frames: `{sheet}`",
        f"- Story page: https://storyforge.driftquant.com/stories/{SID} (admin view)",
        f"- Total time: {round((time.time() - t0) / 60)} min", "", "## Character QC (scene images)",
        *[f"- Scene {int(k) + 1}: {'PASS' if v.get('ok', True) else 'FAIL'}"
          + (f" after {v.get('attempts')} regeneration(s)" if v.get('attempts') else "")
          + (f" — {'; '.join(v.get('issues') or [])}" if v.get('issues') else "")
          + (f" · notes: {'; '.join(v.get('advisory') or [])[:200]}" if v.get('advisory') else "") for k, v in sorted(qc.items(), key=lambda x: int(x[0]))],
        "", "## Clips",
        *[f"- Scene {int(k) + 1}: {v.get('status')} · {v.get('engine')} · takes {v.get('takes')}"
          + (f" · character QC: {'ok' if (v.get('identity') or {}).get('ok', True) else '; '.join(v['identity'].get('issues', []))}" if v.get('identity') else "")
          + (f" · {v.get('reason')[:200]}" if v.get('reason') else "") for k, v in sorted(clips.items(), key=lambda x: int(x[0]))],
        "", "## Log", "```", *lines, "```"]) + "\n")
    todo = Path.home() / "apps/storyforge/OWNER_TODO.md"
    t = todo.read_text()
    item = "- [ ] Watch the 30 s test video (14B clips + character QC): `ops/test30s_report.md`.\n"
    if item not in t:
        todo.write_text(t.replace("## Repo", "## Clip model rollout (2026-10-19)\n" + item + "\n## Repo", 1)
                        if "## Clip model rollout (2026-10-19)" not in t else
                        t.replace("## Clip model rollout (2026-10-19)\n", "## Clip model rollout (2026-10-19)\n" + item, 1))
    log("done")


if __name__ == "__main__":
    asyncio.run(main())
