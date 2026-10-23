"""Character-identity repair of scene stills through the studio GPU queue (tools/studio_storyforge_repair_v001).

Called by pipeline.frame_gate when character QC fails:
  head()  - re-render ONLY the impugned figure's head with ONLY that character's portrait (+ contrasting identity text)
  scene() - re-render the whole scene with every cast portrait as its own reference, contrasting identity anchors and
            left-to-right positions
Both use the same FLUX.2 klein model as the stills batch. Jobs hold studio_local._GLOBAL like clip jobs (FLUX batches
and studio GPU jobs never overlap) and an IDLE ComfyUI is released first, because the queue runner only starts a job on
an idle GPU. The job id is a fingerprint of the inputs, so a restarted render resumes instead of submitting twice.
"""
import asyncio
import hashlib
import os
import json
import time
from pathlib import Path

from services.generation import ProviderFailure

TOOL = os.environ.get("STUDIO_REPAIR_TOOL", "studio_storyforge_repair_v003/repair.py")  # v003 = Qwen-Image-Edit + batches; v002 = FLUX klein
TIMEOUT_S = 45 * 60


def _paths():
    from services.studio_video import _paths as vp
    p = vp()
    p["tool"] = p["root"] / "tools" / TOOL
    p["out"] = p["root"] / "projects" / "storyforge_repairs"
    return p


def available() -> bool:
    p = _paths()
    return p["tool"].exists() and p["python"].exists()


def studio_run_dirs(story_id: str) -> list:
    from services.studio_local import _safe_id
    base = _paths()["root"] / "projects" / f"storyforge_{_safe_id(story_id)}" / "stills_v011"
    return sorted(base.glob("run_*"), key=lambda d: d.stat().st_mtime, reverse=True) if base.exists() else []


def portrait(story_id: str, char_id: str, story: dict = None):
    """The character's reference portrait: the library portrait when the story uses one, else the studio's (newest run
    that has one)."""
    lib = ((story or {}).get("library_refs") or {}).get(char_id)
    if lib and Path(lib).is_file():
        return Path(lib)
    for d in studio_run_dirs(story_id):
        p = d / "characters" / char_id / "candidate.png"
        if p.exists():
            return p
    return None


def scene_text(story_id: str, index: int, fallback: str) -> str:
    """The scene description the stills batch used (its request file), else the chunk's prompt."""
    for d in studio_run_dirs(story_id):
        req = d.parent / f"request_{d.name[4:]}.json"
        try:
            scenes = json.loads(req.read_text()).get("scenes") or []
            if index < len(scenes):
                return scenes[index].get("image_prompt") or fallback
        except (OSError, ValueError):
            continue
    return fallback


BATCH_WINDOW_S = float(os.environ.get("REPAIR_BATCH_WINDOW_S", "25"))
BATCH_MAX = int(os.environ.get("REPAIR_BATCH_MAX", "8"))
_pending: list = []      # [(qid, spec, story_id, index, kind, future)]
_flusher = None


async def _run(kind: str, spec: dict, story_id: str, index: int, note=None) -> Path:
    """Queue one repair. Requests arriving within BATCH_WINDOW_S of each other run as ONE studio job (one ComfyUI
    session, models loaded once — a FLUX repair was ~100 s of loading for ~10 s of work, 2026-10-23)."""
    global _flusher
    p = _paths()
    if not available():
        raise ProviderFailure("studio repair tool not installed", code="NOT_CONFIGURED")
    fp = hashlib.sha256(json.dumps({**spec, "tool": TOOL}, sort_keys=True).encode()).hexdigest()[:10]
    qid = f"sf_repair_{story_id}_s{index + 1:02d}_{kind}_{fp}"
    out = p["out"] / story_id / f"S{index + 1:02d}" / f"{kind}_{fp}"
    spec = {**spec, "out_dir": str(out)}
    done = _result(out)
    if done:
        return done
    fut = asyncio.get_running_loop().create_future()
    _pending.append((qid, spec, story_id, index, kind, fut))
    if note:
        what = f"image edit ({kind})" if kind in ("edit", "inpaint") else f"character repair ({kind})"
        await note(f"Scene {index + 1}: {what} queued for the next studio GPU batch")
    if _flusher is None or _flusher.done():
        _flusher = asyncio.create_task(_flush_loop())
    return await asyncio.wait_for(fut, timeout=TIMEOUT_S + BATCH_WINDOW_S + 600)


def _result(out: Path):
    from services.studio_video import _read
    info = _read(out / "repair.json")
    img = out / "repaired.png"
    return img if info.get("status") == "done" and img.exists() else None


async def _flush_loop():
    while _pending:
        await asyncio.sleep(BATCH_WINDOW_S)  # let concurrent scenes add their repairs
        batch = _pending[:BATCH_MAX]
        del _pending[:len(batch)]
        try:
            await _submit_batch(batch)
        except Exception as e:
            for *_, fut in batch:
                if not fut.done():
                    fut.set_exception(e if isinstance(e, ProviderFailure) else ProviderFailure(str(e)[:300], code="REPAIR_BATCH"))


async def _submit_batch(batch: list):
    from services import studio_local
    from services.studio_video import _read, _release_comfy, _write
    p = _paths()
    items = [b[1] for b in batch]
    story_id = batch[0][2]
    bid = hashlib.sha256(json.dumps([b[0] for b in batch]).encode()).hexdigest()[:10]
    qid = f"sf_repair_{story_id}_batch{len(batch)}_{bid}"
    out = p["out"] / story_id / "batches" / bid
    job_file, spec_file = p["jobs"] / f"{qid}.json", p["specs"] / f"{qid}.spec.json"

    async def _quiet(_text):
        return None

    async with studio_local._GLOBAL:
        if not _read(job_file):
            await _release_comfy(_quiet)
            out.mkdir(parents=True, exist_ok=True)
            spec_file.write_text(json.dumps({"mode": "batch", "items": items, "out_dir": str(out)}, indent=2, ensure_ascii=False))
            _write(job_file, {"id": qid, "priority": 1, "spec_path": str(spec_file),
                              "spec_sha256": hashlib.sha256(spec_file.read_bytes()).hexdigest(), "n_images": 0,
                              "est_min": 2 + 2 * len(items), "depends_on": [], "status": "queued", "source": "storyforge",
                              "out_dir": str(out), "cmd": [str(p["python"]), str(p["tool"]), "--spec", str(spec_file)],
                              "name_prefix": "sfrepair_", "qc": [],
                              "notes": f"StoryForge repair batch: {len(items)} item(s), story {story_id}"})
        deadline = time.monotonic() + TIMEOUT_S
        while True:
            st = (_read(job_file) or {}).get("status") or "queued"
            if st == "done" or st in ("blocked", "cancelled", "failed") or str(st).startswith("refused"):
                break
            if time.monotonic() > deadline:
                raise ProviderFailure(f"repair batch {qid} still {st} after {TIMEOUT_S // 60} min", code="POLL_TIMEOUT")
            if st != "running":
                await _release_comfy(_quiet)
            await asyncio.sleep(10)
    for q, spec, sid, index, kind, fut in batch:
        img = _result(Path(spec["out_dir"]))
        if fut.done():
            continue
        if img:
            fut.set_result(img)
        else:
            err = _read(Path(spec["out_dir"]) / "repair.json").get("error") or st
            fut.set_exception(ProviderFailure(f"repair {q} produced no image: {err}", code="MISSING_ARTIFACT"))


async def head(story_id: str, index: int, image: Path, box: list, char_portrait: Path, prompt: str, seed: int, note=None) -> Path:
    spec = {"mode": "head", "image": str(Path(image).resolve()), "box": [int(v) for v in box],
            "portrait": str(Path(char_portrait).resolve()), "prompt": prompt, "seed": int(seed),
            "image_sha256": hashlib.sha256(Path(image).read_bytes()).hexdigest()}
    return await _run("head", spec, story_id, index, note)


async def scene(story_id: str, index: int, portraits: list, prompt: str, seed: int, note=None,
                width: int = 0, height: int = 0) -> Path:
    if not (width and height):  # follow the video's canvas (16:9 productions draw 1280x720)
        from services import media
        cw, ch = media.canvas()
        width, height = (1280, 720) if cw > ch else (1024, 1024) if cw == ch else (720, 1280)
    spec = {"mode": "scene", "portraits": [str(Path(p).resolve()) for p in portraits], "prompt": prompt, "seed": int(seed),
            "width": int(width), "height": int(height)}
    return await _run("scene", spec, story_id, index, note)


async def edit(story_id: str, index: int, image: Path, instruction: str, seed: int, box: list = None,
               portraits: list = None, note=None) -> Path:
    """Scene image edit: instruction edit of the whole still, or a masked re-render of `box` (inpaint)."""
    spec = {"mode": "inpaint" if box else "edit", "image": str(Path(image).resolve()), "prompt": instruction, "seed": int(seed),
            "portraits": [str(Path(p).resolve()) for p in portraits or []],
            "image_sha256": hashlib.sha256(Path(image).read_bytes()).hexdigest()}
    if box:
        spec["box"] = [int(v) for v in box]
    return await _run(spec["mode"], spec, story_id, index, note)
