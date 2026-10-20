#!/usr/bin/env python
"""Unattended rollout of the Wan2.2-I2V-A14B clip model (approved by the owner 2026-10-19).

Runs as a systemd user unit, so it survives the Claude session ending. Steps:
 1. Scene-2 re-test on the 14B with the two fixes: vision-grounded motion prompt (only what the frame shows) and a
    no-reveal camera (pan_left -> push-in). Queued on the studio GPU queue like any clip.
 2. Objective check: the local vision model counts the people/deities in the source still and in frames of the clip.
    PASS = no frame shows more people than the source (the earlier take invented a woman holding a rat).
 3. PASS -> STUDIO_CLIP_MODEL=wan22_a14b in backend/.env (backup kept). FAIL -> the model is NOT switched.
    Either way the API is restarted (gated: only when no StoryForge job is queued/running) to deploy the prompt fixes.
 4. Report: ops/rollout_a14b_report.md (+ compare.jpg), one line in OWNER_TODO.md.
Log: ~/logs/rollout_a14b.log
"""
import asyncio, base64, hashlib, io, json, os, shutil, subprocess, sys, time
from pathlib import Path

BACKEND = Path.home() / "apps/storyforge/backend"
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)
import dotenv  # noqa: E402
dotenv.load_dotenv(BACKEND / ".env")

S = Path.home() / "studio"
OPS = Path.home() / "apps/storyforge/ops"
REPORT = OPS / "rollout_a14b_report.md"
STORY = "cliptest0000000000000001"
SCENE = 1                      # "Kartikeya mounts his peacock" (0-based)
OUT = S / "projects/storyforge_clips/_ab_a14b/s02_v2"
QID = "sf_ab_a14b_s02_v2"
FFMPEG = str(S / "bin/ffmpeg")
lines = []


def log(msg):
    msg = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(msg, flush=True)
    lines.append(msg)


async def count_people(img_path: Path) -> dict:
    """Local vision model: people/deities and animals visible in one image."""
    import httpx
    from PIL import Image
    from services import llm
    with Image.open(img_path) as im:
        im = im.convert("RGB"); im.thumbnail((768, 768)); buf = io.BytesIO(); im.save(buf, "JPEG", quality=90)
    body = {"model": os.environ.get("OLLAMA_MOTION_VISION_MODEL", "qwen3-vl:30b-a3b-instruct"), "stream": False,
            "format": {"type": "object", "properties": {"people": {"type": "array", "items": {"type": "string"}},
                                                        "animals": {"type": "array", "items": {"type": "string"}}},
                       "required": ["people", "animals"]},
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 300},
            "messages": [{"role": "user", "images": [base64.b64encode(buf.getvalue()).decode()],
                          "content": "List every person or deity figure (humans and human-bodied gods, including elephant-headed "
                                     "figures) visible in this image, one short description each, and separately every animal. "
                                     "Count carefully; include partly visible figures at the edges."}]}
    async with httpx.AsyncClient(timeout=900) as c:
        r = await c.post(f"{llm.ollama_url()}/api/chat", json=body)
        r.raise_for_status()
        return json.loads(r.json()["message"]["content"])


async def wait_for_job(path: Path, timeout_s: int = 3 * 3600) -> str:
    t = time.time()
    while time.time() - t < timeout_s:
        st = json.loads(path.read_text()).get("status")
        if st not in ("queued", "running", "retry_pending"):
            return st
        await asyncio.sleep(30)
    return "timeout"


async def gated_restart(max_wait_s: int = 8 * 3600) -> bool:
    from db import db
    t = time.time()
    while time.time() - t < max_wait_s:
        n = await db.jobs.count_documents({"status": {"$in": ["running", "queued"]}})
        if n == 0:
            subprocess.run(["systemctl", "--user", "restart", "storyforge-api.service"], check=True)
            for _ in range(60):
                code = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "localhost:8001/api/auth/me"],
                                      capture_output=True, text=True).stdout
                if code not in ("", "000"):
                    return True
                await asyncio.sleep(2)
            return False
        log(f"API restart waiting: {n} StoryForge job(s) queued/running")
        await asyncio.sleep(60)
    return False


def set_env(key: str, value: str):
    env = BACKEND / ".env"
    shutil.copyfile(env, BACKEND / f".env.before_{key.lower()}_{time.strftime('%Y%m%d%H%M%S')}")
    rows = [r for r in env.read_text().splitlines() if not r.startswith(f"{key}=")]
    rows += [f"# set by ops/rollout_a14b_20261019.py ({time.strftime('%Y-%m-%d')}): owner-approved switch to the 14B clip model",
             f"{key}={value}"]
    env.write_text("\n".join(rows) + "\n")


async def main():
    from db import db
    import pipeline

    log("rollout start")
    story = await db.stories.find_one({"_id": STORY})
    channel = await db.channels.find_one({"_id": story["channel_id"]}) or {}
    chunk = story["script"]["chunks"][SCENE]
    frame = BACKEND / f"media/frames/{STORY}/{SCENE:02d}.png"
    style = channel.get("style_prefix") or story.get("visual_style") or ""

    # 1. grounded prompt + no-reveal camera, queued on the studio GPU queue
    prompt = await pipeline.grounded_motion_prompt(chunk, frame, style, no_reveal=True)
    log(f"prompt: {prompt}")
    old_spec = json.loads((S / "queue/specs/sf_ab_a14b_s02.spec.json").read_text())
    spec = {**old_spec, "prompt": prompt, "out_dir": str(OUT)}
    sp = S / "queue/specs" / f"{QID}.spec.json"
    job_file = S / "queue/jobs" / f"{QID}.json"
    if not job_file.exists():
        sp.write_text(json.dumps(spec, indent=2, ensure_ascii=False))
        job_file.write_text(json.dumps({
            "id": QID, "priority": 2, "spec_path": str(sp), "spec_sha256": hashlib.sha256(sp.read_bytes()).hexdigest(),
            "n_images": 0, "est_min": 12, "depends_on": [], "status": "queued",
            "cmd": [str(S / "runtime/envs/studio-v007/bin/python"), str(S / "tools/studio_storyforge_i2v_v002/i2v_clip.py"),
                    "--spec", str(sp)],
            "out_dir": str(OUT), "name_prefix": "sfclip_", "qc": [], "source": "storyforge",
            "notes": "A14B re-test: vision-grounded prompt + no-reveal camera (rollout_a14b_20261019)"}, indent=2))
        log(f"queued {QID}")
    st = await wait_for_job(job_file)
    log(f"studio job finished: {st}")

    # 2. objective check
    verdict, detail = "FAIL", {}
    clip = OUT / "clip.mp4"
    if st == "done" and clip.exists():
        meta = json.loads((OUT / "clip.json").read_text())
        dur = float(meta.get("output_s") or 5)
        shots = {}
        for name, t in (("mid", dur * 0.5), ("late", dur * 0.8), ("last", max(0.0, dur - 0.15))):
            p = OUT / f"check_{name}.jpg"
            subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(clip), "-frames:v", "1", str(p)], check=True)
            shots[name] = p
        src = await count_people(frame)
        detail["source"] = src
        worst = 0
        for name, p in shots.items():
            detail[name] = await count_people(p)
            worst = max(worst, len(detail[name]["people"]))
        verdict = "PASS" if worst <= len(src["people"]) else "FAIL"
        detail["gen_s"], detail["qc"] = meta.get("gpu_wall_s"), meta.get("qc", {}).get("metrics", {}).get("ncc")
        # contact sheet: source + 3 frames
        sheet = OUT / "compare.jpg"
        ins = [frame] + [shots[k] for k in ("mid", "late", "last")]
        subprocess.run([FFMPEG, "-v", "error", "-y", *sum([["-i", str(p)] for p in ins], []), "-filter_complex",
                        "".join(f"[{i}:v]scale=-1:560[v{i}];" for i in range(4)) + "".join(f"[v{i}]" for i in range(4)) + "hstack=4",
                        str(sheet)], check=True)
    log(f"check: {verdict} {json.dumps(detail, ensure_ascii=False, default=str)[:1500]}")

    # 3. switch (only on PASS) + gated restart (always: deploys the grounded-prompt fix)
    if verdict == "PASS":
        set_env("STUDIO_CLIP_MODEL", "wan22_a14b")
        log("STUDIO_CLIP_MODEL=wan22_a14b written to backend/.env")
    else:
        log("model NOT switched (check failed or the job did not finish); grounded prompts still deploy")
    ok = await gated_restart()
    log(f"API restart: {'done' if ok else 'NOT done (jobs kept running for 8 h) - restart manually'}")

    # 4. report
    REPORT.write_text("\n".join([
        "# Wan2.2-I2V-A14B rollout (unattended)", "",
        f"- Verdict: **{verdict}** — {'studio clips now use the 14B model' if verdict == 'PASS' else 'studio clips stay on the 5B model'}",
        f"- API restarted: {'yes' if ok else 'no — run `systemctl --user restart storyforge-api` when idle'}",
        f"- Re-test clip: `{clip}`  ·  contact sheet: `{OUT / 'compare.jpg'}`",
        f"- People counted (vision model): {json.dumps({k: len(v['people']) for k, v in detail.items() if isinstance(v, dict) and 'people' in v})}",
        "- Undo: remove `STUDIO_CLIP_MODEL=wan22_a14b` from backend/.env and restart the API.", "", "## Log", "```", *lines, "```"]) + "\n")
    todo = Path.home() / "apps/storyforge/OWNER_TODO.md"
    t = todo.read_text()
    item = (f"- [ ] Review the 14B clip-model rollout result ({verdict}): `ops/rollout_a14b_report.md` and its contact sheet.\n")
    if item not in t:
        todo.write_text(t.replace("## Repo", "## Clip model rollout (2026-10-19)\n" + item + "\n## Repo", 1))
    log("rollout end")


if __name__ == "__main__":
    asyncio.run(main())
