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
import json
import time
from pathlib import Path

from services.generation import ProviderFailure

TOOL = "studio_storyforge_repair_v002/repair.py"  # v002 = v001 head/scene + edit/inpaint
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


async def _run(kind: str, spec: dict, story_id: str, index: int, note=None) -> Path:
    from services import studio_local
    from services.studio_video import _read, _release_comfy, _write

    p = _paths()
    if not available():
        raise ProviderFailure("studio repair tool not installed", code="NOT_CONFIGURED")
    fp = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:10]
    qid = f"sf_repair_{story_id}_s{index + 1:02d}_{kind}_{fp}"
    out = p["out"] / story_id / f"S{index + 1:02d}" / f"{kind}_{fp}"
    spec = {**spec, "out_dir": str(out)}
    job_file, spec_file = p["jobs"] / f"{qid}.json", p["specs"] / f"{qid}.spec.json"

    async def _note(text):
        if note:
            await note(text)

    async with studio_local._GLOBAL:
        job = _read(job_file)
        if not job and not (out / "repair.json").exists():
            await _release_comfy(_note)
            spec_file.write_text(json.dumps(spec, indent=2, ensure_ascii=False))
            job = {"id": qid, "priority": 1, "spec_path": str(spec_file),
                   "spec_sha256": hashlib.sha256(spec_file.read_bytes()).hexdigest(), "n_images": 0, "est_min": 3,
                   "depends_on": [], "status": "queued", "source": "storyforge", "out_dir": str(out),
                   "cmd": [str(p["python"]), str(p["tool"]), "--spec", str(spec_file)], "name_prefix": "sfrepair_", "qc": [],
                   "notes": f"StoryForge character repair ({kind}): story {story_id} scene {index + 1}"}
            _write(job_file, job)
        deadline = time.monotonic() + TIMEOUT_S
        while True:
            st = (_read(job_file) or {}).get("status") or ("done" if (out / "repair.json").exists() else "queued")
            if st == "done" or st in ("blocked", "cancelled", "failed") or str(st).startswith("refused"):
                break
            if time.monotonic() > deadline:
                raise ProviderFailure(f"repair job {qid} still {st} after {TIMEOUT_S // 60} min", code="POLL_TIMEOUT")
            what = f"image edit ({kind})" if kind in ("edit", "inpaint") else f"character repair ({kind})"
            await _note(f"Scene {index + 1}: {what} {'running' if st == 'running' else 'queued'} on the studio GPU")
            if st != "running":
                await _release_comfy(_note)
            await asyncio.sleep(10)
    info = _read(out / "repair.json")
    img = out / "repaired.png"
    if info.get("status") != "done" or not img.exists():
        raise ProviderFailure(f"repair job {qid} produced no image: {info.get('error') or (_read(job_file) or {}).get('status')}",
                              code="MISSING_ARTIFACT")
    return img


async def head(story_id: str, index: int, image: Path, box: list, char_portrait: Path, prompt: str, seed: int, note=None) -> Path:
    spec = {"mode": "head", "image": str(Path(image).resolve()), "box": [int(v) for v in box],
            "portrait": str(Path(char_portrait).resolve()), "prompt": prompt, "seed": int(seed),
            "image_sha256": hashlib.sha256(Path(image).read_bytes()).hexdigest()}
    return await _run("head", spec, story_id, index, note)


async def scene(story_id: str, index: int, portraits: list, prompt: str, seed: int, note=None,
                width: int = 576, height: int = 1024) -> Path:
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
