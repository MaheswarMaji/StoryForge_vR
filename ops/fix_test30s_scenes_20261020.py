#!/usr/bin/env python
"""Repair the flagged scenes of the 30 s test through the product path (per-scene "Regenerate visual" job:
deterministic studio regeneration + character QC loop + re-animation + re-stitch). Report: ops/test30s_fix_report.md"""
import asyncio, json, os, subprocess, sys, time
from pathlib import Path
BACKEND = Path.home() / "apps/storyforge/backend"; sys.path.insert(0, str(BACKEND)); os.chdir(BACKEND)
import dotenv; dotenv.load_dotenv(BACKEND / ".env")
SID = "test30s00000000000000001"; OPS = Path.home() / "apps/storyforge/ops"; lines = []
FF = str(Path.home() / "studio/bin/ffmpeg"); FP = str(Path.home() / "studio/bin/ffprobe")

def log(m):
    m = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {m}"; print(m, flush=True); lines.append(m)

async def main():
    from db import db
    from job_queue import enqueue
    from services.ocr import MEDIA_ROOT
    for idx in (0, 2):
        jid = None
        while not jid:
            jid = await enqueue("segment_fix", SID, f"QC fix scene {idx + 1}", payload={"index": idx, "kind": "visual"})
            if not jid: await asyncio.sleep(30)
        log(f"scene {idx + 1}: queued {jid}"); last = ""
        while True:
            j = await db.jobs.find_one({"_id": jid}); st = await db.stories.find_one({"_id": SID}, {"stage": 1})
            cur = f"{j['status']} · {st.get('stage', '')}"
            if cur != last: log(cur); last = cur
            if j["status"] in ("done", "failed", "cancelled"): break
            await asyncio.sleep(30)
        if j.get("error"): log(f"scene {idx + 1} job error: {j['error'][:400]}")
    s = await db.stories.find_one({"_id": SID}); m = s.get("media") or {}
    final = MEDIA_ROOT / "final" / f"{SID}.mp4"; sheet = OPS / "test30s_fix_frames.jpg"
    dur = float(subprocess.run([FP, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(final)], capture_output=True, text=True).stdout or 0)
    shots = []
    for n in range(8):
        p = OPS / f"_f{n}.jpg"; subprocess.run([FF, "-v", "error", "-y", "-ss", f"{dur * (n + 0.5) / 8:.2f}", "-i", str(final), "-frames:v", "1", "-vf", "scale=-1:480", str(p)], check=True); shots.append(p)
    subprocess.run([FF, "-v", "error", "-y", *sum([["-i", str(p)] for p in shots], []), "-filter_complex", "".join(f"[{i}:v]" for i in range(8)) + "hstack=8", str(sheet)], check=True)
    for p in shots: p.unlink()
    qc = m.get("frame_qc") or {}; clips = m.get("clip_report") or {}
    (OPS / "test30s_fix_report.md").write_text("\n".join([
        "# 30 s test — scene repair through the product path", "", f"- Story status: **{s.get('status')}** — {s.get('stage')}",
        f"- Video: `{final}` ({round(dur, 1)} s) · frames: `{sheet}`", "", "## Character QC",
        *[f"- Scene {int(k) + 1}: {'PASS' if v.get('ok', True) else 'FAIL'} (regenerations: {v.get('attempts', 0)}) {'; '.join(v.get('issues') or [])[:300]}" for k, v in sorted(qc.items(), key=lambda x: int(x[0]))],
        "", "## Clips", *[f"- Scene {int(k) + 1}: {v.get('status')} · takes {v.get('takes')} · {(v.get('reason') or '')[:200]}" for k, v in sorted(clips.items(), key=lambda x: int(x[0]))],
        "", "## Log", "```", *lines, "```"]) + "\n")
    log("done")

asyncio.run(main())
