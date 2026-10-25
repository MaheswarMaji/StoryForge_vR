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
    if not res["ok"] and res.get("heard"):
        # second opinion that ignores spelling variants Whisper writes for the same spoken words — "कृष्ण … अपरम्पार"
        # heard as "क्रिश्न … अप्रमपार" scored 0.74 and failed a clean line (Garuda scene 45, 2026-10-25); short
        # lines suffer most because one variant weighs a lot. Mumbled or wrong speech still fails on the skeleton.
        sk = skeleton_ratio(text, res["heard"])
        res["skeleton"] = round(sk, 3)
        if sk >= SKELETON_MIN:
            res["ok"], res["note"] = True, f"spelling variants only (consonant skeleton {sk:.2f})"
    return res


SKELETON_MIN = float(os.environ.get("VOICE_QC_SKELETON_MIN", "0.85"))
_SAME = str.maketrans({"ष": "श", "स": "श", "ण": "न", "व": "ब", "ढ": "ड", "ऋ": "र"})


def skeleton(text: str) -> str:
    """Devanagari consonant skeleton: vowel signs, virama, nukta, anusvara/chandrabindu/visarga and independent vowels
    dropped, near-homophones merged (ष/श/स, ण/न, व/ब), ृ read as र."""
    import re
    t = str(text or "").replace("\u0943", "र")                      # ृ → र (कृष्ण ~ क्रिश्न)
    t = re.sub(r"[\u093A-\u094F\u0951-\u0957\u0962\u0963\u0900-\u0903\u093C]", "", t)   # signs, virama, nukta
    t = re.sub(r"[\u0904-\u0914\u0960\u0961]", "", t)              # independent vowels
    t = t.translate(_SAME)
    return re.sub(r"[^\u0915-\u0939\u0958-\u095F]", "", t)          # consonants only


def skeleton_ratio(a: str, b: str) -> float:
    import difflib
    x, y = skeleton(a), skeleton(b)
    return difflib.SequenceMatcher(None, x, y).ratio() if x and y else 0.0
