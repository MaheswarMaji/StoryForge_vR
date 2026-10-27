"""Local Studio image-to-video for clip mode, through the studio GPU queue.

One scene clip = one queue job running ~/studio/tools/studio_storyforge_i2v_v001/i2v_clip.py (Wan2.2-TI2V-5B,
portrait). StoryForge never runs the GPU model itself:

  * GPU arbitration: the queue runner only starts a job on a fully idle GPU, and StoryForge's FLUX image batches leave
    ComfyUI resident. So each clip holds studio_local._GLOBAL (the lock image batches already take) for its whole life,
    and an IDLE ComfyUI is stopped before submission. Other stories' image batches interleave between clips.
  * Restart-safe: the job id is a fingerprint of (story, segment, frame bytes, prompt, settings, take). A restarted
    produce job finds the existing queue job and resumes polling - it never submits the same GPU work twice.
  * Cancellation: a still-queued job is withdrawn (status "cancelled"); a running GPU job is never killed (studio rule),
    its result is simply not used.
"""
import asyncio
import hashlib
import json
import os
import signal
import time
from pathlib import Path

import httpx

from services.generation import ProviderFailure


def _root() -> Path:
    return Path(os.environ.get("STUDIO_ROOT", "/home/siddhesh/studio"))


# Clip models (STUDIO_CLIP_MODEL). Both tools share one spec/output contract.
#   wan22_5b:   Wan2.2-TI2V-5B, 121 frames @24 fps, 30 steps  (tools/studio_storyforge_i2v_v001)
#   wan22_a14b: Wan2.2-I2V-A14B fp8 + lightx2v 4-step LoRAs via ComfyUI, 81 frames @16 fps -> 32 fps (…_v002)
CLIP_MODELS = {
    "wan22_5b": {"tool": "studio_storyforge_i2v_v001", "frames": 121, "steps": 30, "min": {"480": 20, "720": 50}},
    "wan22_a14b": {"tool": "studio_storyforge_i2v_v002", "frames": 81, "steps": 4, "min": {"480": 12, "720": 40}},  # 480 measured 2026-10-19: ~11.3 min
}


def clip_model() -> str:
    m = os.environ.get("STUDIO_CLIP_MODEL", "wan22_5b").strip()
    return m if m in CLIP_MODELS else "wan22_5b"


def _paths():
    root = _root()
    return {
        "root": root,
        "python": root / "runtime/envs/studio-v007/bin/python",
        "tool": root / "tools" / CLIP_MODELS[clip_model()]["tool"] / "i2v_clip.py",
        "jobs": root / "queue/jobs", "specs": root / "queue/specs", "hold": root / "queue/HOLD",
        "out": root / "projects/storyforge_clips",
        "comfy": (root / "runtime/comfyui").resolve() if (root / "runtime/comfyui").exists() else root / "runtime/comfyui",
    }


def settings() -> dict:
    res = os.environ.get("STUDIO_CLIP_RES", "480").strip()
    return {
        "res": res if res in ("480", "720") else "480",
        "upscale": os.environ.get("STUDIO_CLIP_UPSCALE", "general").strip() or "general",
        "model": clip_model(), "frames": CLIP_MODELS[clip_model()]["frames"],
        "steps": int(os.environ.get("STUDIO_CLIP_STEPS") or CLIP_MODELS[clip_model()]["steps"]),
        "priority": int(os.environ.get("STUDIO_CLIP_PRIORITY", "2")),
        "timeout_s": int(os.environ.get("STUDIO_CLIP_TIMEOUT_SECONDS", str(6 * 3600))),
        "stop_comfy": os.environ.get("STUDIO_CLIP_STOP_COMFY", "true").strip().lower() in ("1", "true", "yes"),
    }


def gpu_minutes_per_clip() -> int:
    """GPU minutes per 5 s take incl. upscale/model load (5B measured on the A2: 480p ~17, 720p ~48)."""
    s = settings()
    return CLIP_MODELS[s["model"]]["min"][s["res"]]


def check():
    p = _paths()
    missing = [str(p[k]) for k in ("python", "tool", "jobs", "specs") if not p[k].exists()]
    if missing:
        return False, "Studio clip tool not installed: " + ", ".join(missing)
    return True, "ok"


# ---------- queue job files ----------
def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict):
    tmp = path.with_suffix(".sftmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    tmp.replace(path)


def _queue_position(job_id: str, priority: int) -> int:
    ahead = 0
    for f in _paths()["jobs"].glob("*.json"):
        j = _read(f)
        if j.get("id") == job_id:
            continue
        if j.get("status") == "running":
            ahead += 1
        elif j.get("status") in ("queued", "retry_pending") and not j.get("depends_on") and (
                (j.get("priority", 9), str(f)) < (priority, str(_paths()["jobs"] / f"{job_id}.json"))):
            ahead += 1
    return ahead


def _any_queue_job_running() -> bool:
    return any(_read(f).get("status") == "running" for f in _paths()["jobs"].glob("*.json"))


# ---------- ComfyUI hand-off ----------
def _comfy_pids() -> list:
    comfy = _paths()["comfy"]
    pids = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            cmd = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            cwd = (proc / "cwd").resolve()
        except OSError:
            continue
        if "main.py" in cmd and (cwd == comfy or str(comfy / "main.py") in cmd):
            pids.append(int(proc.name))
    return pids


async def _release_comfy(note) -> None:
    """Stop the ComfyUI that image batches leave resident - only when it is idle and no queue job is running."""
    pids = _comfy_pids()
    if not pids or not settings()["stop_comfy"]:
        return
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            q = (await c.get("http://127.0.0.1:8188/queue")).json()
        if q.get("queue_running") or q.get("queue_pending"):
            await note("Waiting for the studio image renderer to finish")
            return
    except Exception:
        pass  # not answering HTTP: treat as idle leftover
    if _any_queue_job_running():
        return
    from services import studio_local
    if studio_local.any_stills_alive():  # a render's stills batch: its ComfyUI is busy, not a leftover
        return
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for _ in range(30):
        if not _comfy_pids():
            break
        await asyncio.sleep(1)
    for pid in _comfy_pids():
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    print(f"[studio_video] stopped idle ComfyUI {pids} to free the GPU for a clip job", flush=True)


# ---------- public API ----------
def fingerprint(story_id: str, segment: int, frame: Path, prompt: str, take: int) -> str:
    s = settings()
    h = hashlib.sha256()
    h.update(Path(frame).read_bytes())
    h.update(json.dumps([story_id, segment, prompt, s["res"], s["upscale"], s["frames"], s["steps"], take]
                        + ([s["model"]] if s["model"] != "wan22_5b" else [])).encode())  # 5B keeps its old fingerprints
    return h.hexdigest()


MOTION_TOOL = "studio_storyforge_motion_v001/motion_transfer.py"   # roadmap #10: Wan2.2-Animate-2-14B
MOTION_MIN = int(os.environ.get("STUDIO_MOTION_MIN", "25"))


def motion_available() -> bool:
    return (_root() / "tools" / MOTION_TOOL).exists() and (_root() / "runtime/envs/wan-animate2-v006/bin/python").exists()


async def generate_clip(story_id: str, segment: int, frame: Path, prompt: str, out_path: Path, *,
                        take: int = 1, seed: int = 0, note=None, job_id: str = "", driver: Path = None) -> dict:
    """Render one clip via the studio queue. Returns {"video": path, "qc": {...}, "status": ...}; raises ProviderFailure.
    With `driver` (a motion-reference video) the still performs that motion (motion transfer tool) instead of i2v."""
    from job_queue import JobCancelled, is_cancelled
    from services import studio_local

    ok, msg = check()
    if not ok:
        raise ProviderFailure(msg, code="NOT_CONFIGURED")

    async def _note(text):
        if note:
            await note(text)

    s, p = settings(), _paths()
    fp = fingerprint(story_id, segment, frame, prompt, take)
    if driver:
        if not motion_available():
            raise ProviderFailure("motion transfer tool / Wan Animate env not installed", code="NOT_CONFIGURED")
        fp = hashlib.sha256((fp + hashlib.sha256(Path(driver).read_bytes()).hexdigest()).encode()).hexdigest()
    qid = f"sf_{'mt_' if driver else ''}{story_id}_s{segment + 1:02d}_t{take}_{fp[:8]}"
    job_file, spec_file = p["jobs"] / f"{qid}.json", p["specs"] / f"{qid}.spec.json"
    out_dir = p["out"] / story_id / f"S{segment + 1:02d}" / f"take{take}_{fp[:8]}"

    # The whole clip holds the image-batch lock: a FLUX batch and a Wan job never share the A2.
    await _note(f"Scene {segment + 1}: waiting for the studio GPU")
    async with studio_local.gpu():
        job = _read(job_file)
        if not job:
            if (out_dir / "clip.json").exists():
                job = {"status": "done"}  # finished earlier, job file archived
            else:
                await _release_comfy(_note)
                spec = {"image": str(Path(frame).resolve()), "prompt": prompt, "out_dir": str(out_dir),
                        "res": s["res"], "frames": s["frames"], "steps": s["steps"], "seed": int(seed),
                        "upscale": s["upscale"], "deliver": "1080x1920", "out_fps": 30}  # = media.FPS: no 32→30 judder
                tool = p["tool"]
                if driver:
                    spec = {"image": spec["image"], "driver": str(Path(driver).resolve()), "prompt": prompt,
                            "out_dir": str(out_dir), "frames": 81, "seed": int(seed), "upscale": s["upscale"],
                            "deliver": "1080x1920", "out_fps": 30}
                    tool = p["root"] / "tools" / MOTION_TOOL
                p["specs"].mkdir(parents=True, exist_ok=True)
                spec_file.write_text(json.dumps(spec, indent=2, ensure_ascii=False))
                job = {"id": qid, "priority": s["priority"], "spec_path": str(spec_file),
                       "spec_sha256": hashlib.sha256(spec_file.read_bytes()).hexdigest(), "n_images": 0,
                       "est_min": MOTION_MIN if driver else gpu_minutes_per_clip(), "depends_on": [], "status": "queued",
                       "cmd": [str(p["python"]), str(tool), "--spec", str(spec_file)],
                       "out_dir": str(out_dir), "name_prefix": "sfclip_", "qc": [], "source": "storyforge",
                       "notes": f"StoryForge {'motion transfer' if driver else 'clip'}: story {story_id} scene {segment + 1} take {take}"}
                _write(job_file, job)
        deadline = time.monotonic() + s["timeout_s"]
        started = None
        while True:
            job = _read(job_file) or job
            st = job.get("status")
            if st == "done":
                break
            if st in ("blocked", "cancelled") or str(st).startswith("refused"):
                raise ProviderFailure(f"Studio clip job {qid} ended as {st}"
                                      + (f": {job.get('env_probe') or ''}" if str(st).startswith("refused") else ""),
                                      code="STUDIO_" + str(st).upper())
            if job_id and is_cancelled(job_id):
                if st in ("queued", "retry_pending"):
                    job["status"] = "cancelled"; job["cancelled_by"] = "storyforge"
                    _write(job_file, job)
                raise JobCancelled()
            if time.monotonic() > deadline:
                raise ProviderFailure(f"Studio clip job {qid} still {st} after {s['timeout_s'] // 3600} h — it keeps its id; "
                                      "re-producing resumes it instead of rendering again.", code="POLL_TIMEOUT")
            if st == "running":
                started = started or time.monotonic()
                await _note(f"Scene {segment + 1}: animating on the studio GPU "
                            f"({int((time.monotonic() - started) // 60)} of ~{MOTION_MIN if driver else gpu_minutes_per_clip()} min)")
            elif p["hold"].exists():
                await _note(f"Scene {segment + 1}: studio queue is on HOLD")
            else:
                await _release_comfy(_note)
                ahead = _queue_position(qid, s["priority"])
                await _note(f"Scene {segment + 1}: queued on the studio GPU"
                            + (f" ({ahead} job(s) ahead)" if ahead else ""))
            await asyncio.sleep(15)

    clip = _read(out_dir / "clip.json")
    video = Path(clip.get("video") or out_dir / "clip.mp4")
    if clip.get("status") not in ("generated", "qc_failed") or not video.exists():
        raise ProviderFailure(f"Studio clip job {qid} produced no clip: {clip.get('error') or clip.get('status')}",
                              code="MISSING_ARTIFACT")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(video.read_bytes())
    return {"provider": "studio", "status": clip["status"], "qc": clip.get("qc") or {}, "queue_job": qid,
            "gpu_wall_s": clip.get("gpu_wall_s"), "out_dir": str(out_dir)}


async def qc_clip(video: Path, source: Path) -> dict:
    """Same CPU QC the studio tool runs, for clips from other engines (Veo). {} if the studio QC is unavailable."""
    p = _paths()
    cli = p["tool"].parent / "qc_cli.py"
    if not (p["python"].exists() and cli.exists()):
        return {}
    proc = await asyncio.create_subprocess_exec(
        str(p["python"]), str(cli), "--video", str(video), "--source", str(source),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env={**os.environ, "CUDA_VISIBLE_DEVICES": ""})
    out, err = await proc.communicate()
    if proc.returncode != 0:
        print(f"[studio_video] clip QC failed: {err.decode(errors='replace')[-300:]}", flush=True)
        return {}
    try:
        return json.loads(out.decode().strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {}
