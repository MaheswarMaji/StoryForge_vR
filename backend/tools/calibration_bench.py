"""Calibration bench: the real production stages on fixed fixtures, measured and compared with the calibrated levels
(owner 2026-10-24: "the pipeline should be robust enough to produce quality videos every time"). A model, prompt or code
change that silently degrades a stage shows up here before it spoils a video.

  stills  — fixture story's chunks → frame text → Qwen stills (production stills tool) → QC + repair ladder
            (pipeline.frame_gate, isolated story id). Metrics: first-pass clean, after-ladder clean, safe shots.
  script  — fixture topics → agents.write_script (Gemini first, staged local fallback) → script gates, storyline check,
            virality v2. Metrics: gates clean, storyline ok, virality.

It yields to production: it does not start while a render job is queued or running and stops between scenes if one
appears. Results: db.bench_results + Telegram. Run: tools/calibration_bench.py [stills|script|all] [--scenes N]
"""
import argparse
import asyncio
import copy
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

B = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(B)); os.chdir(B)
import dotenv  # noqa: E402
dotenv.load_dotenv(B / ".env")

from db import db  # noqa: E402

# fixtures: the owner package (staging, sleeping/kneeling poses, crowds, 2-3 character scenes) and a deity story
STILLS_FIXTURES = ["6adaf7ab464bead55f3a145d"]
SCRIPT_FIXTURES = ["6ad9b9b1a9ae410fe40e0c96"]          # Garuda & Hanuman (420 s)
LEVELS = {"first_pass_clean": 0.70, "after_ladder_clean": 0.90, "safe_shots_max": 0.10, "virality_min": 85}
OUT = Path.home() / "studio" / "projects" / "storyforge_bench"
RENDER_JOBS = ["produce", "auto_repair", "segment_fix", "edit_request"]


async def production_busy() -> bool:
    return bool(await db.jobs.count_documents({"type": {"$in": RENDER_JOBS}, "status": {"$in": ["queued", "running"]}}))


async def bench_stills(sid: str, max_scenes: int) -> dict:
    import pipeline
    from services import frame_text, scene_direction, studio_local, studio_repair
    from services.limits import PART_SCENES
    s = await db.stories.find_one({"_id": sid})
    ch = await db.channels.find_one({"_id": s.get("channel_id")}) or {}
    story = copy.deepcopy(s)
    aid = f"bench_{sid[-6:]}_{datetime.utcnow():%Y%m%d%H%M}"
    story["_id"] = aid
    story["library_refs"] = {**(s.get("library_refs") or {}),
                             **{c["id"]: str(studio_repair.portrait(sid, c["id"], s)) for c in s.get("characters") or []
                                if studio_repair.portrait(sid, c["id"], s)}}
    chunks = story["script"]["chunks"][:max_scenes]
    for c in chunks:
        for k in ("image_prompt", "crowd", "frame_text", "safe_shot"):
            c.pop(k, None)
    t0 = time.time()
    scene_direction.reconcile_cast(story, chunks)
    await frame_text.apply(story, chunks)
    t_text = time.time() - t0
    out = OUT / aid
    out.mkdir(parents=True, exist_ok=True)
    root, python, script = studio_local.paths()
    frames = []
    for part in range(0, len(chunks), PART_SCENES):
        sub = {**story, "script": {**story["script"], "chunks": chunks[part:part + PART_SCENES]}}
        req = studio_local.build_request(sub, ch, f"{aid}_p{part // PART_SCENES}", prefs_refs=story["library_refs"])
        rq = out / f"request_p{part // PART_SCENES}.json"
        rq.write_text(json.dumps(req, ensure_ascii=False, indent=1))
        run = out / f"run_p{part // PART_SCENES}"
        if await production_busy():
            return {"aborted": "production job appeared"}
        async with studio_local.gpu():
            await asyncio.to_thread(subprocess.run, [str(python), str(script), "--story", str(rq), "--output", str(run)],
                                    cwd=str(Path(script).parent), capture_output=True, timeout=7200)
        for k, sc in enumerate(req["scenes"]):
            frames.append(run / "scenes" / sc["id"] / "r001" / "candidate.png")
    t_stills = time.time() - t0 - t_text
    ctx = {"story": story, "story_id": aid, "mode": "clip", "style": json.loads((out / "request_p0.json").read_text())["style"],
           "chunks": chunks}
    os.environ["FRAME_QC_RETRIES"] = "0"   # the studio fresh-composition rung needs a DB story; the bench skips it
    res = []
    for i, f in enumerate(frames):
        if await production_busy():
            return {"aborted": f"production job appeared at scene {i + 1}"}
        if not f.exists():
            res.append({"ok": False, "attempts": 0, "missing": True})
            continue
        frame = out / f"{i:02d}.png"
        shutil.copy(f, frame)
        r = await pipeline.frame_gate(ctx, i, chunks[i], frame)
        res.append({k: r.get(k) for k in ("ok", "attempts", "actions", "issues", "skipped")})
    n = len(res) or 1
    m = {"kind": "stills", "fixture": sid, "scenes": len(res),
         "first_pass_clean": round(sum(1 for r in res if r.get("ok") and not r.get("attempts")) / n, 3),
         "after_ladder_clean": round(sum(1 for r in res if r.get("ok")) / n, 3),
         "safe_shots": sum(1 for r in res for a in r.get("actions") or [] if a.startswith("safe shot")),
         "missing": sum(1 for r in res if r.get("missing")),
         "minutes": {"frame_text": round(t_text / 60, 1), "stills": round(t_stills / 60, 1),
                     "qc_ladder": round((time.time() - t0 - t_text - t_stills) / 60, 1)},
         "dir": str(out)}
    m["below"] = [k for k in ("first_pass_clean", "after_ladder_clean") if m[k] < LEVELS[k]] + \
                 (["safe_shots"] if m["safe_shots"] / n > LEVELS["safe_shots_max"] else [])
    return m


async def bench_script(sid: str) -> dict:
    import tasks
    from services import agents, virality
    s = await db.stories.find_one({"_id": sid})
    ch = await db.channels.find_one({"_id": s.get("channel_id")}) or {}
    target = int(s.get("target_seconds") or 420)
    t0 = time.time()
    roster, _ = await agents.plan_cast(s, ch)
    script, _ = await agents.write_script(s, ch, target, roster=roster)
    q = tasks._script_quality_issues(script, target)
    story = {**s, "script": script, "characters": roster}
    flow = await agents.story_flow_check(story)
    v = await virality.score(story, flow)
    m = {"kind": "script", "fixture": sid, "minutes": round((time.time() - t0) / 60, 1),
         "scenes": len(script.get("chunks") or []), "gate_issues": sorted(q), "storyline_ok": flow.get("ok"),
         "storyline_problems": len(flow.get("problems") or []), "virality": v.get("total"), "critic_ok": v.get("critic_ok"),
         "caps": v.get("caps")}
    m["below"] = (["gates"] if q else []) + ([] if flow.get("ok") else ["storyline"]) + \
                 (["virality"] if (v.get("total") or 0) < LEVELS["virality_min"] else [])
    return m


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", nargs="?", default="all", choices=["stills", "script", "all"])
    ap.add_argument("--scenes", type=int, default=24)
    a = ap.parse_args()
    if await production_busy():
        print("production render queued/running — bench skipped (production first)", flush=True)
        return
    results = []
    if a.what in ("stills", "all"):
        for sid in STILLS_FIXTURES:
            results.append(await bench_stills(sid, a.scenes))
    if a.what in ("script", "all"):
        for sid in SCRIPT_FIXTURES:
            if await production_busy():
                break
            results.append(await bench_script(sid))
    for r in results:
        r["at"] = datetime.utcnow()
        await db.bench_results.insert_one(dict(r))
        print(json.dumps(r, default=str, ensure_ascii=False), flush=True)
    try:
        from health import telegram
        lines = []
        for r in results:
            if r.get("aborted"):
                lines.append(f"• bench stopped: {r['aborted']}")
            elif r["kind"] == "stills":
                lines.append(f"• stills ({r['scenes']} scenes): first pass {r['first_pass_clean']:.0%}, after ladder "
                             f"{r['after_ladder_clean']:.0%}, safe shots {r['safe_shots']}"
                             + (f" ⚠️ below level: {r['below']}" if r["below"] else " ✓"))
            else:
                lines.append(f"• script: {r['scenes']} scenes, gates {r['gate_issues'] or 'clean'}, storyline "
                             f"{'ok' if r['storyline_ok'] else 'PROBLEMS'}, virality {r['virality']}"
                             + (f" ⚠️ below level: {r['below']}" if r["below"] else " ✓"))
        if lines:
            telegram("🧪 StoryForge calibration bench\n" + "\n".join(lines))
    except Exception as e:
        print(f"telegram skipped: {e}", flush=True)

asyncio.run(main())
