"""Lip-sync talking characters (roadmap #9) through the studio GPU queue (tools/studio_storyforge_lipsync_v001,
LatentSync 1.5). Applied to an animated scene clip (the raw studio take, before captions are burned in) when the scene
is marked "lipsync": true; the narration is the driving audio. Best for a scene where one character speaks in close or
medium shot. A clip with no detectable human face keeps its original motion (status no_face).
"""
import asyncio
import hashlib
import json
import time
from pathlib import Path

from services.generation import ProviderFailure

TOOL = "studio_storyforge_lipsync_v001/lipsync.py"
TIMEOUT_S = 90 * 60


def _paths():
    from services.studio_video import _paths as vp
    p = vp()
    p["tool"] = p["root"] / "tools" / TOOL
    p["lip_python"] = p["root"] / "runtime/envs/lipsync-v001/bin/python"
    p["out"] = p["root"] / "projects" / "storyforge_lipsync"
    return p


def available() -> bool:
    p = _paths()
    return p["tool"].exists() and p["lip_python"].exists()


async def apply(story_id: str, index: int, video: Path, audio: Path, note=None) -> Path:
    """Lip-synced copy of `video` driven by `audio`. Raises ProviderFailure (code NO_FACE when no face was found)."""
    from services import studio_local
    from services.studio_video import _read, _release_comfy, _write

    p = _paths()
    if not available():
        raise ProviderFailure("lip-sync tool / env not installed", code="NOT_CONFIGURED")
    h = hashlib.sha256(Path(video).read_bytes() + Path(audio).read_bytes()).hexdigest()[:10]
    qid = f"sf_lip_{story_id}_s{index + 1:02d}_{h}"
    out = p["out"] / story_id / f"S{index + 1:02d}" / h
    spec = {"video": str(Path(video).resolve()), "audio": str(Path(audio).resolve()), "out_dir": str(out), "steps": 20,
            "guidance": 1.5, "seed": int(h[:6], 16)}
    job_file, spec_file = p["jobs"] / f"{qid}.json", p["specs"] / f"{qid}.spec.json"

    async def _note(text):
        if note:
            await note(text)

    async with studio_local._GLOBAL:
        job = _read(job_file)
        if not job and not (out / "lipsync.json").exists():
            await _release_comfy(_note)
            spec_file.write_text(json.dumps(spec, indent=2))
            job = {"id": qid, "priority": 2, "spec_path": str(spec_file),
                   "spec_sha256": hashlib.sha256(spec_file.read_bytes()).hexdigest(), "n_images": 0, "est_min": 6,
                   "depends_on": [], "status": "queued", "source": "storyforge", "out_dir": str(out),
                   "cmd": [str(p["python"]), str(p["tool"]), "--spec", str(spec_file)], "name_prefix": "sflip_", "qc": [],
                   "notes": f"StoryForge lip-sync: story {story_id} scene {index + 1}"}
            _write(job_file, job)
        deadline = time.monotonic() + TIMEOUT_S
        while True:
            st = (_read(job_file) or {}).get("status") or ("done" if (out / "lipsync.json").exists() else "queued")
            if st in ("done", "blocked", "cancelled", "failed") or str(st).startswith("refused") or (out / "lipsync.json").exists():
                break
            if time.monotonic() > deadline:
                raise ProviderFailure(f"lip-sync job {qid} still {st} after {TIMEOUT_S // 60} min", code="POLL_TIMEOUT")
            await _note(f"Scene {index + 1}: lip-sync {'running' if st == 'running' else 'queued'} on the studio GPU")
            if st != "running":
                await _release_comfy(_note)
            await asyncio.sleep(10)
    info = _read(out / "lipsync.json")
    clip = out / "clip.mp4"
    if info.get("status") != "done" or not clip.exists():
        raise ProviderFailure(f"lip-sync {info.get('status') or 'failed'}: {str(info.get('error') or '')[-300:]}",
                              code="NO_FACE" if info.get("status") == "no_face" else "MISSING_ARTIFACT")
    return clip
