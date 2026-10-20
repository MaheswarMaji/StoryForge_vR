"""Parallax "living still" clips on the CPU (backend/tools/parallax.py in the studio vision env).

The tool runs as a subprocess so torch never loads into the API process. Failures raise; callers fall back to Ken Burns.
"""
import asyncio
import os
from pathlib import Path

PY = Path(os.environ.get("PARALLAX_PYTHON", str(Path.home() / "studio/runtime/envs/vision/bin/python")))
TOOL = Path(__file__).resolve().parent.parent / "tools" / "parallax.py"
TIMEOUT = float(os.environ.get("PARALLAX_TIMEOUT_SECONDS", "420"))
_SEM = asyncio.Semaphore(max(1, int(os.environ.get("PARALLAX_CONCURRENCY", "2"))))
FX_FOR_MOOD = {"devotional": "devotional", "moral": "moral", "happy": "happy", "suspense": "suspense",
               "horror": "horror", "sad": "sad", "action": "action"}


def available() -> tuple:
    if not PY.exists():
        return False, f"parallax env missing: {PY}"
    if not (Path.home() / "studio/runtime/vision/Depth-Anything-V2/checkpoints/depth_anything_v2_vits.pth").exists():
        return False, "Depth-Anything-V2 weights missing"
    return True, "ok"


async def parallax_clip(frame: Path, out: Path, seconds: float, W: int, H: int, camera: str = "zoom_in",
                        fx: str = "none", seed: int = 0) -> Path:
    ok, msg = available()
    if not ok:
        raise RuntimeError(msg)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".part.mp4")
    async with _SEM:
        proc = await asyncio.create_subprocess_exec(
            str(PY), str(TOOL), "--image", str(frame), "--out", str(tmp), "--seconds", f"{seconds:.2f}",
            "--w", str(W), "--h", str(H), "--camera", camera or "zoom_in", "--fx", FX_FOR_MOOD.get(fx, "none"),
            "--seed", str(seed), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env={**os.environ, "CUDA_VISIBLE_DEVICES": "", "OMP_NUM_THREADS": "4"})
        try:
            _, err = await asyncio.wait_for(proc.communicate(), timeout=TIMEOUT)
        except asyncio.TimeoutError:
            proc.kill()
            raise RuntimeError(f"parallax timed out after {TIMEOUT:.0f}s")
    if proc.returncode != 0 or not tmp.exists():
        raise RuntimeError(f"parallax failed: {err.decode(errors='replace')[-300:]}")
    tmp.replace(out)
    return out
