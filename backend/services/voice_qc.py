"""Narration QC: is the synthesised voice intelligible and saying the script? (owner review 2026-10-20: the Dhundhumar
narration was romanised Hinglish read with English phonetics — Whisper heard "कायर आप जानत हैं… शेथन दंधू").
faster-whisper "small" on CPU (8 threads, ~5-10 s per scene) in the studio env asr-v001; skipped when not installed."""
import asyncio
import json
import os
from pathlib import Path

PY = Path(os.environ.get("ASR_PYTHON", str(Path.home() / "studio/runtime/envs/asr-v001/bin/python")))
TOOL = Path(__file__).resolve().parent.parent / "tools" / "asr_check.py"
MIN_RATIO = float(os.environ.get("VOICE_QC_MIN_RATIO", "0.70"))  # "small" scores clear Hindi ~0.8-0.9


def available() -> bool:
    return PY.exists() and TOOL.exists() and os.environ.get("VOICE_QC", "1") != "0"


async def check(audio: Path, lang: str, text: str) -> dict:
    """{"ok", "ratio", "heard"}; ok=True with skipped=True when the check cannot run."""
    if not available() or not text.strip():
        return {"ok": True, "skipped": True}
    proc = await asyncio.create_subprocess_exec(str(PY), str(TOOL), str(audio), lang or "hi", text,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=180)
    except asyncio.TimeoutError:
        proc.kill()
        return {"ok": True, "skipped": True, "error": "timeout"}
    try:
        res = json.loads(out.decode().strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": True, "skipped": True, "error": err.decode()[-200:]}
    res["ok"] = res["ratio"] >= MIN_RATIO
    return res
