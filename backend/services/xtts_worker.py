"""Client for tools/xtts_worker.py: one long-lived XTTS process, started on first use and stopped after idling.

Used for the XTTS narration fallback and for cloned voices (speaker_wav). Requests are serialized (one model instance).
"""
import asyncio
import json
import os
import time
import uuid
from pathlib import Path

PY = Path(os.environ.get("XTTS_PYTHON", str(Path.home() / "studio/runtime/miniforge/envs/xtts/bin/python")))
TOOL = Path(__file__).resolve().parent.parent / "tools" / "xtts_worker.py"
IDLE_SECONDS = float(os.environ.get("XTTS_IDLE_SECONDS", "600"))
LOAD_TIMEOUT = float(os.environ.get("XTTS_LOAD_TIMEOUT_SECONDS", "240"))
CALL_TIMEOUT = float(os.environ.get("XTTS_CALL_TIMEOUT_SECONDS", "300"))

_proc = None
_lock = asyncio.Lock()
_last_used = 0.0
_reaper = None


def available() -> bool:
    return PY.exists() and TOOL.exists()


async def _start():
    global _proc, _reaper
    _proc = await asyncio.create_subprocess_exec(
        str(PY), str(TOOL), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=1 << 20)
    line = await asyncio.wait_for(_proc.stdout.readline(), timeout=LOAD_TIMEOUT)
    if not line or not json.loads(line).get("ready"):
        await _stop()
        raise RuntimeError("xtts worker failed to start")
    if _reaper is None or _reaper.done():
        _reaper = asyncio.get_running_loop().create_task(_reap())


async def _stop():
    global _proc
    if _proc and _proc.returncode is None:
        _proc.kill()
        await _proc.wait()
    _proc = None


async def _reap():
    """Free ~2 GB of RAM when narration is idle."""
    while True:
        await asyncio.sleep(60)
        if _proc is None:
            return
        if time.time() - _last_used > IDLE_SECONDS and not _lock.locked():
            async with _lock:
                await _stop()
            return


async def synthesize(text: str, lang: str, out_wav: Path, speaker_wav: str = None, speaker: str = None):
    """Write out_wav. Raises RuntimeError on failure (the worker is restarted on the next call)."""
    global _last_used
    if not available():
        raise RuntimeError(f"xtts env missing: {PY}")
    async with _lock:
        if _proc is None or _proc.returncode is not None:
            await _start()
        rid = uuid.uuid4().hex
        req = {"id": rid, "text": text, "lang": lang, "out": str(out_wav), "speaker_wav": speaker_wav, "speaker": speaker}
        try:
            _proc.stdin.write((json.dumps(req, ensure_ascii=False) + "\n").encode())
            await _proc.stdin.drain()
            while True:
                line = await asyncio.wait_for(_proc.stdout.readline(), timeout=CALL_TIMEOUT)
                if not line:
                    raise RuntimeError("xtts worker exited")
                resp = json.loads(line)
                if resp.get("id") == rid:
                    break
        except (asyncio.TimeoutError, RuntimeError, ValueError, BrokenPipeError, ConnectionResetError) as e:
            await _stop()
            raise RuntimeError(f"xtts worker: {e or type(e).__name__}")
        finally:
            _last_used = time.time()
    if not resp.get("ok"):
        raise RuntimeError(f"xtts: {resp.get('error')}")
