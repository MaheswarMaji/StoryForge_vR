"""Narration QC: is the synthesised voice intelligible and saying the script? (owner review 2026-10-20: the Dhundhumar
narration was romanised Hinglish read with English phonetics — Whisper heard "कायर आप जानत हैं… शेथन दंधू").
faster-whisper large-v3-turbo on CPU (since 2026-10-22; "small" heard garbled Hindi and could not tell a mispronounced
word from its own error) in the studio env asr-v001. A check that cannot run is reported as skipped — and the final
gate blocks on skipped scenes (it used to count them as intelligible)."""
import asyncio
import json
import os
from pathlib import Path

PY = Path(os.environ.get("ASR_PYTHON", str(Path.home() / "studio/runtime/envs/asr-v001/bin/python")))
TOOL = Path(__file__).resolve().parent.parent / "tools" / "asr_check.py"
MIN_RATIO = float(os.environ.get("VOICE_QC_MIN_RATIO", "0.80"))  # large-v3-turbo + matra-preserving score: clear Hindi 0.88-0.98 (benchmark 2026-10-22)


def available() -> bool:
    return PY.exists() and TOOL.exists() and os.environ.get("VOICE_QC", "1") != "0"


async def check(audio: Path, lang: str, text: str) -> dict:
    """{"ok", "ratio", "heard"}; ok=True with skipped=True when the check cannot run."""
    if not available() or not text.strip():
        return {"ok": True, "skipped": True}
    res, err = None, ""
    for attempt in range(2):  # one retry: a loaded CPU can stall the first run
        proc = await asyncio.create_subprocess_exec(str(PY), str(TOOL), str(audio), lang or "hi", text,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, e = await asyncio.wait_for(proc.communicate(), timeout=420)
        except asyncio.TimeoutError:
            proc.kill()
            err = "timeout"
            continue
        try:
            res = json.loads(out.decode().strip().splitlines()[-1])
            break
        except (ValueError, IndexError):
            err = e.decode()[-200:]
    if res is None:
        return {"ok": True, "skipped": True, "error": err}
    res["ok"] = res["ratio"] >= MIN_RATIO
    return res
