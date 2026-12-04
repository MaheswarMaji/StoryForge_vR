"""LLM routing: local Ollama (strict primary) -> cloud APIs (only when Ollama not configured).

Task → Model assignment
-----------------------
fast=True      Light JSON, metadata, quick structured output  → llama3.1:8b
default        Script writing, story generation, creative     → qwen2.5:72b
reasoning=True QA, editor pass, fact-check, improvements      → deepseek-r1:32b
vision=True    Image-prompt enrichment, visual understanding  → qwen3-vl:32b-instruct

All four are overridable via env:
  OLLAMA_MODEL, OLLAMA_FAST_MODEL, OLLAMA_REASONING_MODEL, OLLAMA_VISION_MODEL

Local-only policy
-----------------
When OLLAMA_BASE_URL is set, cloud APIs (Gemini/OpenAI/HF) are NEVER called for
text generation. If Ollama is unreachable the job fails with a clear error.
Cloud keys are still used for images, video and TTS.

JSON Schema enforcement
-----------------------
Every structured call passes a JSON Schema via Ollama's `format` parameter, so
the sampler cannot emit a non-conforming shape (e.g. character_sheet as a
plain string instead of {"anchor": "..."}). If the local Ollama build rejects
schema, the call transparently falls back to `format="json"` — the pipeline
normalizers in services/pipeline_guard.py keep the run alive either way.
"""
import asyncio
import json
import os
import re
import time
from pathlib import Path

# Cloud fallback model (used only when OLLAMA_BASE_URL is empty)
_CLOUD_MODEL = os.environ.get("OPENAI_TEXT_MODEL", "gpt-5.4")
LLM_IN_PRICE = 2.5e-6
LLM_OUT_PRICE = 1.0e-5


# ─────────────────────────────── Ollama model selectors ──────────────────────

def ollama_url() -> str:
    return (os.environ.get("OLLAMA_BASE_URL") or "").strip().rstrip("/")


def ollama_main_model() -> str:
    return (os.environ.get("OLLAMA_MODEL") or "qwen2.5:72b").strip()


def ollama_fast_model() -> str:
    return (os.environ.get("OLLAMA_FAST_MODEL") or "llama3.1:8b").strip()


def ollama_reasoning_model() -> str:
    return (os.environ.get("OLLAMA_REASONING_MODEL") or "deepseek-r1:32b").strip()


def ollama_vision_model() -> str:
    return (os.environ.get("OLLAMA_VISION_MODEL") or "qwen3-vl:32b-instruct").strip()


def is_local_only() -> bool:
    return bool(ollama_url())


def _free_ram_gb() -> float:
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / (1024 * 1024)
    except OSError:
        pass
    return 0.0


def pick_creative_model() -> str:
    big = ollama_main_model()
    small = ollama_reasoning_model()
    return big if _free_ram_gb() >= 48.0 else small


def _select_model(fast=False, reasoning=False, vision=False) -> str:
    if vision:
        return ollama_vision_model()
    if reasoning:
        return ollama_reasoning_model()
    if fast:
        return ollama_fast_model()
    return ollama_main_model()


# ─────────────────────────────── JSON Schemas ────────────────────────────────
# Enforced by Ollama's sampler via the `format` field. A model cannot emit a
# response that violates the schema. If the local Ollama build doesn't support
# schema in `format`, the call falls back to "json" (see _ollama_json).

_CHARACTER_SCHEMA = {
    "type": "object",
    "required": ["id", "name", "description"],
    "properties": {
        "id":          {"type": "string"},
        "name":        {"type": "string"},
        "description": {"type": "string"},
    },
}

from services import shots as _shots  # noqa: E402  (closed shot / camera vocabularies for the script schema)

_SCRIPT_SCHEMA = {
    "type": "object",
    "required": ["chunks"],
    "properties": {
        "chunks": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["beat", "voiceover", "visual", "cast"],
                # closed vocabularies and length caps: an open "music_mood" string ran into an endless
                # "suspenseful_horror_..._to_create_a_sense_of_..." chain until the 24k-token ceiling — the 1-2 h
                # runaway script attempts (captured 2026-10-24, ~/logs/llm_runaway). The grammar now cannot loop.
                "properties": {
                    "beat":         {"type": "string", "enum": ["hook", "story", "action", "twist", "climax", "lesson"]},
                    "voiceover":    {"type": "string", "minLength": 1, "maxLength": 420},
                    "visual":       {"type": "string", "minLength": 10, "maxLength": 600},
                    "video_prompt": {"type": "string", "maxLength": 800},
                    "camera":       {"type": "string", "enum": _shots.CAMERA_KEYS},
                    "shot":         {"type": "string", "enum": _shots.SHOT_KEYS},
                    "sfx":          {"type": "array", "maxItems": 4, "items": {"type": "string", "maxLength": 40}},
                    "emotion":      {"type": "string", "maxLength": 30},
                    "music_mood":   {"type": "string", "enum": ["devotional", "suspense", "horror", "moral", "action",
                                                                "sad", "happy"]},  # services/media.MOODS
                    "cast":         {"type": "array", "maxItems": 4, "items": {"type": "string", "maxLength": 40}},
                },
            },
        },
        "characters": {
            "type": "array",
            "items": _CHARACTER_SCHEMA,
        },
        "character_sheet": {
            "type": "object",
            "properties": {"anchor": {"type": "string"}},
        },
        "voice":    {"type": "object"},
        "music":    {"type": "object"},
        "cta_text": {"type": "string"},
    },
}

_PLAN_CAST_SCHEMA = {
    "type": "object",
    "required": ["characters"],
    "properties": {"characters": {"type": "array", "items": _CHARACTER_SCHEMA}},
}

_METADATA_SCHEMA = {
    "type": "object",
    "properties": {
        "title":          {"type": "string"},
        "description":    {"type": "string"},
        "hashtags":       {"type": "array", "items": {"type": "string"}},
        "thumbnail_text": {"type": "string"},
    },
}

_QA_SCHEMA = {
    "type": "object",
    "properties": {
        "passed": {"type": "boolean"},
        "score":  {"type": "number"},
        "checks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name":   {"type": "string"},
                    "passed": {"type": "boolean"},
                    "detail": {"type": "string"},
                },
            },
        },
        "issues":      {"type": "array", "items": {"type": "string"}},
        "suggestions": {"type": "array", "items": {"type": "string"}},
    },
}

_EDITOR_SCHEMA = {
    "type": "object",
    "properties": {
        "factual_ok": {"type": "boolean"},
        "corrections": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["index"],
                "properties": {
                    "index":        {"type": "integer"},
                    "voiceover":    {"type": "string"},
                    "visual":       {"type": "string"},
                    "video_prompt": {"type": "string"},
                    "reason":       {"type": "string"},
                },
            },
        },
        "hook_line":            {"type": "string"},
        "silence_before_index": {"type": "integer"},
        "viral_score":          {"type": "object"},
        "editor_notes":         {"type": "array", "items": {"type": "string"}},
    },
}

_IMPROVE_SCHEMA = {
    "type": "object",
    "properties": {
        "scope": {"type": "string"},
        "why":   {"type": "string"},
        "edits": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["index"],
                "properties": {
                    "index":        {"type": "integer"},
                    "voiceover":    {"type": "string"},
                    "visual":       {"type": "string"},
                    "video_prompt": {"type": "string"},
                    "reason":       {"type": "string"},
                },
            },
        },
        "hook_line":     {"type": "string"},
        "expected_gain": {"type": "integer"},
    },
}

_REVIEW_EDIT_SCHEMA = {
    "type": "object",
    "properties": {
        "edits": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["index"],
                "properties": {
                    "index":     {"type": "integer"},
                    "voiceover": {"type": "string"},
                    "visual":    {"type": "string"},
                    "video_prompt": {"type": "string"},
                    "camera":    {"type": "string"},
                    "shot":      {"type": "string"},
                    "sfx":       {"type": "array", "items": {"type": "string"}},
                    "emotion":   {"type": "string"},
                    "cast":      {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "summary": {"type": "string"},
    },
}

# Keyed by session name (preferred) or generation kind.
_CAST_METADATA_SCHEMA = {
    "type": "object",
    "properties": {
        "casts": {
            "type": "object",
            "additionalProperties": {
                "type": "array",
                "items": {"type": "string"},
            },
        },
    },
}

_SCHEMAS = {
    # staged long-script writer (services/script_staged): outline count/order are checked in code
    "script-outline": {"type": "object", "required": ["title_hindi", "title_english", "scenes"], "properties": {
        "title_hindi": {"type": "string", "maxLength": 120}, "title_english": {"type": "string", "maxLength": 90},
        "scenes": {"type": "array", "minItems": 3, "maxItems": 60, "items": {
            "type": "object", "required": ["beat", "event", "cast"], "properties": {
                "beat": {"type": "string", "enum": ["hook", "story", "action", "twist", "climax", "lesson"]},
                "event": {"type": "string", "maxLength": 170},
                "cast": {"type": "array", "maxItems": 4, "items": {"type": "string", "maxLength": 40}}}}}}},
    "script-section": _SCRIPT_SCHEMA,
    "frame-text": {"type": "object", "required": ["visual", "crowd"],
                   "properties": {"visual": {"type": "string"}, "crowd": {"type": "boolean"}}},
    "script":          _SCRIPT_SCHEMA,
    # ONE scene, the fields regenerate_chunk reads — the whole-script schema ({"chunks": [...]}) made every director
    # "rewrite script" fail as "incomplete data" (director check 2026-10-27)
    "segment-script":  {"type": "object", "required": ["voiceover", "visual", "video_prompt", "cast"],
                        "properties": {"voiceover": {"type": "string", "maxLength": 600},
                                       "visual": {"type": "string", "maxLength": 600},
                                       "video_prompt": {"type": "string", "maxLength": 1500},
                                       "cast": {"type": "array", "maxItems": 4, "items": {"type": "string", "maxLength": 40}}}},
    "plan-cast":       _PLAN_CAST_SCHEMA,
    "cast-metadata-fix": _CAST_METADATA_SCHEMA,
    "meta":            _METADATA_SCHEMA,
    "qa":              _QA_SCHEMA,
    "editor":          _EDITOR_SCHEMA,
    "improve":         _IMPROVE_SCHEMA,
    "review-edits":    _REVIEW_EDIT_SCHEMA,
    # services/story_dedup: is a new story one already made? (owner 2026-11-28)
    "story-dedup":     {"type": "object", "required": ["same_as", "reason"],
                        "properties": {"same_as": {"type": "string", "maxLength": 40},
                                       "reason": {"type": "string", "maxLength": 300}}},
}


def _schema_for(session: str, kind: str):
    if session and session in _SCHEMAS:
        return _SCHEMAS[session]
    # Session names like "segment-script-3" map to "segment-script"
    if session:
        base = re.sub(r"-\d+$", "", session)
        if base in _SCHEMAS:
            return _SCHEMAS[base]
    return _SCHEMAS.get(kind, "json")


# ─────────────────────────────── Ollama call ─────────────────────────────────

_GEN_BOUNDS = {
    "fast":      {"num_ctx": 4096,  "num_predict": 900,  "temperature": 0},
    # Script writing / story segmentation / book-splitting: these must hold the full source
    # text PLUS emit a potentially long structured shot list (many chunks × several fields
    # each, plus a character list). 3000/8192 was routinely too small for scripts with more
    # than a handful of scenes — the model hit the num_predict ceiling mid-JSON-string,
    # producing truncated output that failed to parse on every one of its 3 retries (each
    # retry re-running the full generation to the same ceiling, so the old budget was also
    # the slower option, not just the wrong one). Both bounds are env-tunable.
    "default":   {"num_ctx": int(os.environ.get("OLLAMA_DEFAULT_NUM_CTX", "16384")),
                  "num_predict": int(os.environ.get("OLLAMA_DEFAULT_NUM_PREDICT", "10000")),
                  "temperature": 0.2},
    # reasoning budget is env-tunable: qwen2.5:14b benefits from a larger cap
    # than deepseek-r1's 3000 (which is mostly eaten by <think> tokens).
    "reasoning": {"num_ctx": 12288,
                  "num_predict": int(os.environ.get("OLLAMA_REASONING_NUM_PREDICT", "3000")),
                  "temperature": 0},
    "vision":    {"num_ctx": 8192,  "num_predict": 1600, "temperature": 0},
}


CREATIVE_SESSIONS = {"frame-text", "script-outline", "script-section", "script", "segment-script", "plan-cast", "director", "native-script", "asset-needs", "editor", "improve", "rewrite", "story-flow", "virality-critic"}  # editor: its edits overwrite the Hindi narration — qwen2.5:14b mistranslated (शपथ for curse)
# (layers, GB of weights per layer, MB of KV cache per layer per 1k context tokens)
_MODEL_LAYERS = {"gemma3:12b": (49, 0.165, 1.4),  # measured 2026-10-24: 9.1 GB @4k ctx, 10.9 GB @32k
                 "qwen2.5:32b": (64, 0.31, 4), "qwen2.5:14b": (48, 0.19, 4), "qwen2.5:72b": (80, 0.59, 4),
                 "deepseek-r1:32b": (64, 0.31, 4), "llama3.1:8b": (32, 0.15, 4), "gemma3:27b": (62, 0.28, 8),
                 "aya-expanse:32b": (40, 0.50, 4), "gemma4:31b": (60, 0.33, 8), "gemma4:26b": (30, 0.60, 8)}


async def _free_gpu_layers(model: str, num_ctx: int = 4096, background_ok: bool = False) -> int:
    """Layers of a creative model to offload when the A2 is FREE (owner 2026-10-22: "even GPU can be explored if free"):
    no studio job queued/running and enough free VRAM; 0 = stay on CPU. Videos always keep priority."""
    import subprocess
    if os.environ.get("CREATIVE_GPU", "1") == "0":
        return 0
    try:
        from services import studio_local, studio_video
        if studio_local._GLOBAL.locked():
            print("[llm] GPU busy with a studio job — CPU for this call", flush=True)
            return 0
        if _call_priority() >= 2 and not background_ok:  # new scripts / background: leave the GPU to a video being rendered
            from db import db
            if await db.jobs.count_documents({"type": {"$in": ["produce", "auto_repair", "restage"]}, "status": "running"}, limit=1):
                print("[llm] a render is running — background call stays on the CPU", flush=True)
                return 0
        from services.studio_video import _read
        p = studio_video._paths()
        busy = [f.stem for f in p["jobs"].glob("*.json") if (_read(f) or {}).get("status") in ("queued", "running", "retry_pending")]
        if busy:
            print(f"[llm] studio queue busy ({busy[0][:40]}) — CPU for this call", flush=True)
            return 0
        free = int(subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True, timeout=15).stdout.split()[0])
        # VRAM held by StoryForge's own GPU Ollama (a text model kept loaded between calls, or vision QC) is ours to
        # reuse: counting it as used sent the next call of a batch to the CPU
        try:
            import httpx
            async with httpx.AsyncClient(timeout=10) as c:
                gurl = (os.environ.get("VISION_OLLAMA_URL") or "").rstrip("/")
                if gurl:
                    ps = (await c.get(f"{gurl}/api/ps")).json().get("models", [])
                    free += sum(int(m.get("size_vram") or 0) for m in ps) >> 20
        except Exception as e:
            print(f"[llm] could not read the GPU Ollama's loaded models ({type(e).__name__}: {str(e)[:100]})", flush=True)
    except Exception as e:
        print(f"[llm] GPU check failed ({type(e).__name__}: {str(e)[:120]}) — CPU for this call", flush=True)
        return 0
    layers, gb, kv_mb = _MODEL_LAYERS.get(model, (40, 0.3, 8))
    usable = (free - 2000) / 1024  # ~2 GB for compute buffers; the KV cache of each offloaded layer is counted below
    per_layer = gb + kv_mb * num_ctx / 1024 / 1024
    n = max(0, min(layers, int(usable / per_layer))) if usable > 4 else 0
    if n < layers:
        # all or nothing: with part of a 26-27B model on the GPU the rest starved on the shared CPU — gemma4:26b with
        # 17/30 layers on the A2 ran 0.2 tok/s, gemma3:27b ~3 tok/s, no faster than all-CPU (calibration 2026-10-24),
        # and it held the card. A model that fits whole (gemma3:12b: 16 tok/s) gets the GPU.
        print(f"[llm] {model} does not fit the GPU whole ({n}/{layers} layers in {free} MiB) — CPU for this call", flush=True)
        return 0
    return n


def _ollama_num_thread() -> int:
    # cores lent by the core governor (tools/core_governor.py) while RLKB groups are idle
    try:
        gov = json.loads((Path.home() / "logs" / "core_governor.json").read_text())
        if int(gov.get("threads") or 0) > 24:
            return int(gov["threads"])
    except Exception:
        pass
    try:
        env = os.environ.get("OLLAMA_NUM_THREAD", "").strip()
        if env:
            return max(1, int(env))
    except ValueError:
        pass
    cores = os.cpu_count() or 8
    return max(4, cores - 8)


def _ollama_concurrency() -> int:
    try:
        return max(1, int(os.environ.get("OLLAMA_CONCURRENCY", "1")))
    except ValueError:
        return 1


_OLLAMA_SEM = None


# Who goes first when the Ollama slot frees up (owner 2026-10-22: a render waited 82 min for two new scripts):
# a video being finished, then fixes, then new scripts, then background work. FIFO within a priority.
# "segment" (book story detection) is background work since it reads the whole book: ~165 calls of ~12 min for a
# 977-page Puran (2026-11-28) — at 1 it would have held the single slot ahead of every script for a day and more
JOB_PRIORITY = {"produce": 0, "auto_repair": 0, "restage": 0,
                "segment": 3, "segment_fix": 1, "edit_request": 1, "improve": 1, "background": 1, "element": 1,
                "character_portrait": 1, "translate": 1, "variants": 1,
                "script": 2, "script_segment": 2,
                "news": 3, "engagement": 3, "ocr": 3, "publish": 3}


def _call_priority() -> int:
    from services.generation import generation_context
    jt = (generation_context.get() or {}).get("job_type")
    return JOB_PRIORITY.get(jt, 3) if jt else 1  # no job: an interactive request


class _PrioritySlot:
    """Counting slot like asyncio.Semaphore, but a freed slot goes to the highest-priority waiter."""

    def __init__(self, n: int):
        self._free, self._waiters, self._seq = n, [], 0

    def locked(self) -> bool:
        return self._free <= 0

    async def acquire(self, priority: int):
        import heapq
        if self._free > 0 and not self._waiters:
            self._free -= 1
            return
        fut = asyncio.get_running_loop().create_future()
        self._seq += 1
        entry = [priority, self._seq, fut]
        heapq.heappush(self._waiters, entry)
        try:
            await fut
        except BaseException:
            if fut.done() and not fut.cancelled():
                self.release()  # granted while being cancelled: pass the slot on
            else:
                entry[2] = None  # tombstone
            raise

    def release(self):
        import heapq
        while self._waiters:
            _, _, fut = heapq.heappop(self._waiters)
            if fut is not None and not fut.done():
                fut.set_result(True)
                return
        self._free += 1


def _ollama_semaphore() -> _PrioritySlot:
    global _OLLAMA_SEM
    if _OLLAMA_SEM is None:
        _OLLAMA_SEM = _PrioritySlot(_ollama_concurrency())
    return _OLLAMA_SEM


class RunawayGeneration(ValueError):
    """The model fell into a loop (repeated block or endless whitespace) and was stopped early."""


def _runaway(text: str) -> str:
    """Why a still-streaming reply is a loop, or "". 2026-10-23: gemma3 script calls ran 1.3-2 h on the CPU to the
    24k-token ceiling (110-130 KB, ~5x a real script) three times in a row before anyone saw the text."""
    if len(text) < 3000:
        return ""
    if re.search(r"\s{400,}$", text[-2000:]):
        return "endless whitespace"
    probe = text[-300:]
    if probe.strip() and text[-12000:].count(probe) >= 3:
        return "the same 300-character block repeated 3 times"
    return ""


def _save_reply(kind: str, model: str, content: str, why: str) -> str:
    d = Path(os.path.expanduser("~/logs/llm_runaway"))
    try:
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{time.strftime('%Y%m%d_%H%M%S')}_{model.replace(':', '_')}_{kind}.txt"
        f.write_text(f"# {why}\n{content}", encoding="utf-8")
        return str(f)
    except OSError:
        return ""


async def _job_heartbeat():
    """Tokens arriving are progress: one stage can hold several 10-13 min CPU replies (gemma3:27b at ~6 tok/s), which
    read as "no progress for 60+ min" (7 false RED alerts 2026-10-22..23) and, past 120 min, an API restart by the
    self-heal. Only a reply that is streaming beats — a hung model still shows as stuck."""
    from services.generation import generation_context
    job_id = (generation_context.get() or {}).get("job_id")
    if not job_id:
        return
    try:
        from datetime import datetime, timezone
        from db import db
        await db.jobs.update_one({"_id": job_id, "status": "running"}, {"$set": {"heartbeat_at": datetime.now(timezone.utc)}})
    except Exception:
        pass


async def _acquire_beating(sem: "_PrioritySlot", prio: int):
    """Take the slot, beating the job's heartbeat every minute while queued. A render waiting behind another job's
    CPU call is not stuck: 2026-11-29..12-03 renders waited up to 3.8 h for the slot without a beat, the self-heal
    read that as "no progress for 120 min" and cancelled ~15 of them ("Stalled twice")."""
    acq = asyncio.ensure_future(sem.acquire(prio))
    try:
        while True:
            done, _ = await asyncio.wait({acq}, timeout=60)
            if done:
                acq.result()
                return
            await _job_heartbeat()
    except BaseException:
        if not acq.done():
            acq.cancel()  # _PrioritySlot.acquire tombstones its entry / passes on a slot granted meanwhile
        elif not acq.cancelled() and acq.exception() is None:
            sem.release()  # granted, but we are being cancelled before using it
        raise


async def _stream_chat(client, url: str, payload: dict, kind: str) -> tuple:
    """POST /api/chat streaming; returns (status, body) where body is the final message dict (content joined) or the
    error text. Stops early with RunawayGeneration when the reply loops."""
    parts, n, final = [], 0, {}
    beat = time.monotonic()
    async with client.stream("POST", url, json={**payload, "stream": True}) as r:
        if r.status_code != 200:
            return r.status_code, (await r.aread()).decode(errors="replace")
        async for line in r.aiter_lines():
            if not line.strip():
                continue
            ev = json.loads(line)
            piece = (ev.get("message") or {}).get("content") or ""
            parts.append(piece)
            n += len(piece)
            if time.monotonic() - beat > 60:
                beat = time.monotonic()
                await _job_heartbeat()
            if ev.get("done"):
                final = ev
                break
            if n >= 3000 and n % 2000 < len(piece) + 1:
                text = "".join(parts)
                why = _runaway(text)
                if why:
                    path = _save_reply(kind, payload["model"], text, why)
                    raise RunawayGeneration(f"generation loop stopped after {len(text)} chars: {why} (saved {path})")
    final.setdefault("message", {})["content"] = "".join(parts)
    return 200, final


def _gpu_text_model() -> str:
    """owner 2026-12-04 ("As proposed"): a render's text checks run on this model on the idle A2 instead of gemma3:27b on
    the shared CPU (one 680-token check took 6.5 h there under load). "" turns it off."""
    return os.environ.get("OLLAMA_GPU_TEXT_MODEL", "gemma3:12b").strip()


async def _gpu_text_allowed() -> bool:
    """Only while db.settings gpu_text.until is in the future. Owner 2026-12-04: "only for this time, keep GPU exclusively
    for its main purpose" — a one-off to clear the stalled backlog; afterwards the A2 draws stills/clips only."""
    try:
        from datetime import datetime, timezone
        from db import db
        doc = await db.settings.find_one({"key": "gpu_text"}) or {}
        until = doc.get("until")
        if not until:
            return False
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) < until
    except Exception:
        return False


async def _gpu_route(model: str, num_ctx: int) -> tuple:
    """(model, layers) for a video's own call (priority 0-1) that would otherwise run on the CPU: the GPU text model,
    once the A2 is free. A library batch or a still/clip job holds it a few minutes — wait up to GPU_TEXT_WAIT_S for it
    rather than queue behind the CPU (hours); still busy then → (model, 0), the CPU as before."""
    import time
    gm = _gpu_text_model()
    prio = _call_priority()
    if not gm or prio > 2 or model == gm or not await _gpu_text_allowed():
        return model, 0
    # owner 2026-12-04 "Get bhagwat stories in production at earliest even with use of GPU": a new script's local checks
    # (priority 2) use the card too, when it is free at that moment — never waiting, so a video keeps first claim
    deadline = time.monotonic() + (int(os.environ.get("GPU_TEXT_WAIT_S", "900")) if prio <= 1 else 0)
    while True:
        n = await _free_gpu_layers(gm, num_ctx, background_ok=prio == 2)
        if n:
            print(f"[llm] {model} → {gm} on the GPU for this {'video' if prio <= 1 else 'script'} call", flush=True)
            return gm, n
        if time.monotonic() > deadline:
            print(f"[llm] GPU still busy after {os.environ.get('GPU_TEXT_WAIT_S', '900')} s — {model} on the CPU", flush=True)
            return model, 0
        await _job_heartbeat()
        await asyncio.sleep(20)


async def _ollama_json(system: str, prompt: str, model: str = "",
                       kind: str = "default", session: str = "", nudge: int = 0) -> dict:
    """One JSON chat completion via Ollama, with schema enforcement + cache."""
    import time

    import httpx

    base = ollama_url()
    if not base:
        raise RuntimeError("OLLAMA_BASE_URL is not set")
    _model = (model or ollama_main_model()).strip()
    creative = session in CREATIVE_SESSIONS
    if creative and not model:
        _model = os.environ.get("OLLAMA_SCRIPT_MODEL", "gemma3:27b").strip()  # writing quality: 8B/14B broke Hindi
    bounds = dict(_GEN_BOUNDS.get(kind, _GEN_BOUNDS["default"]))
    if session in ("script", "rewrite"):
        # a 30-48 scene Hindi script in JSON needs more than 10,000 tokens: the reply was cut at the ceiling and each of 3
        # attempts failed after 30-40 min (Muchukunda 2026-10-23, ~4 h lost)
        bounds["num_predict"] = max(int(bounds.get("num_predict", 0)), int(os.environ.get("SCRIPT_NUM_PREDICT", "24000")))
    # the context must hold the whole prompt plus the reply: Ollama silently drops the start of an over-long prompt
    # (2026-10-22: a 46k-char fact-check prompt ran in 12k tokens, i.e. the editor never read most of the script).
    # ~2.5 chars/token is conservative for Devanagari + JSON.
    need = int((len(system) + len(prompt)) / 2.5) + bounds["num_predict"] + 256
    if need > bounds["num_ctx"]:
        bounds["num_ctx"] = min(32768, -(-need // 1024) * 1024)

    # Content-addressed cache
    from services.llm_cache import get as _cache_get, put as _cache_put
    # the schema is part of the answer: a reply cached under an older schema (e.g. the open music_mood that looped)
    # must not be served after the schema changes
    import hashlib as _hl
    ckind = f"{kind}|{_hl.sha256(json.dumps(_schema_for(session, kind), sort_keys=True).encode()).hexdigest()[:12]}"
    cached = await _cache_get(_model, system, prompt, ckind)
    if cached is not None:
        print(f"[llm] <- ollama {_model} cache hit kind={kind}", flush=True)
        return cached

    format_value = _schema_for(session, kind)
    gpu_layers = await _free_gpu_layers(_model, bounds["num_ctx"]) if creative else 0
    if not gpu_layers:
        _model, gpu_layers = await _gpu_route(_model, bounds["num_ctx"])
        if gpu_layers:
            cached = await _cache_get(_model, system, prompt, ckind)
            if cached is not None:
                print(f"[llm] <- ollama {_model} cache hit kind={kind}", flush=True)
                return cached
    if gpu_layers:
        # the shared :11434 server runs with CUDA_VISIBLE_DEVICES="" (other apps stay off the GPU), so num_gpu sent
        # there was silently ignored and every "GPU" creative call ran on the contended CPU at 3-5 tok/s (found
        # 2026-10-23). GPU calls go to StoryForge's own GPU Ollama.
        base = (os.environ.get("VISION_OLLAMA_URL") or base).rstrip("/")
    if gpu_layers:
        # Ollama reuses an already-loaded copy whatever num_gpu says: a CPU-resident copy (left by a call made while
        # the GPU was busy) kept gemma3 at 100% CPU next to an idle A2 (2026-10-22) — unload it first
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                ps = (await c.get(f"{base}/api/ps")).json().get("models", [])
                if any(m.get("name") == _model and not m.get("size_vram") for m in ps):
                    await c.post(f"{base}/api/generate", json={"model": _model, "keep_alive": 0})
        except Exception:
            pass
    payload = {
        "model":       _model,
        "stream":      False,
        "format":      format_value,
        # GPU: stay loaded between the calls of a batch (a 17 GB reload took ~100 s); studio_local.gpu() unloads it
        # before any image/clip job. CPU creative copies are dropped at once (RAM).
        "keep_alive":  "5m" if gpu_layers else 0 if creative else "10m",
        # gemma4/qwen3.x "thinking" would spend minutes of hidden tokens before the JSON; the gates judge the output
        **({"think": False} if _model.split(":")[0] in ("gemma4", "qwen3.5", "qwen3.6", "qwen3") else {}),
        "options":     {"num_gpu": gpu_layers, "num_thread": _ollama_num_thread(), **bounds,
                        # after a loop: discourage repetition and move off the deterministic path that looped
                        **({"repeat_penalty": 1.15, "repeat_last_n": 512,
                            "temperature": max(0.5, bounds.get("temperature", 0))} if nudge else {})},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user",   "content": prompt},
        ],
    }
    prompt_len = len(system) + len(prompt)
    t0 = time.monotonic()
    # a GPU call does not take the CPU slot: the studio lock below serialises the card (2026-12-04: video checks bound
    # for the idle A2 waited hours behind CPU calls)
    sem = _PrioritySlot(1) if gpu_layers else _ollama_semaphore()
    prio = _call_priority()
    if sem.locked():
        print(f"[llm] .. ollama {_model} kind={kind} waiting on CPU slot "
              f"(concurrency={_ollama_concurrency()}, priority {prio})", flush=True)
    await _acquire_beating(sem, prio)
    try:
        wait_elapsed = time.monotonic() - t0
        schema_note = " schema" if format_value != "json" else ""
        print(f"[llm] -> ollama {_model} @{base.rsplit(':', 1)[-1]} start kind={kind}{schema_note} "
              f"(prompt≈{prompt_len} chars, num_ctx={bounds['num_ctx']}, "
              f"num_predict={bounds['num_predict']}, num_gpu={gpu_layers}, "
              f"waited {wait_elapsed:.1f}s for CPU slot)", flush=True)
        gen_t0 = time.monotonic()
        # long creative generations on CPU run for tens of minutes; a fixed 600 s timeout killed them (2026-10-22)
        timeout = max(600, int(bounds.get("num_predict", 2000)) / (8 if gpu_layers else 2) + 300)
        # streamed so a loop is seen within minutes, not at the ceiling hours later
        async def _go():
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, read=600)) as client:
                st, b = await _stream_chat(client, f"{base}/api/chat", payload, kind)
                # Ollama builds without JSON Schema support in `format` answer 400 ("format"/"grammar"): fall back
                # to "json" — the pipeline normalizers keep shape drift from breaking the run
                if st == 400 and format_value != "json" and any(w in str(b)[:400].lower()
                                                               for w in ("format", "schema", "grammar")):
                    print("[llm] ollama rejected JSON schema — retrying with format=json", flush=True)
                    payload["format"] = "json"
                    st, b = await _stream_chat(client, f"{base}/api/chat", payload, kind)
                if st != 200:
                    raise RuntimeError(f"ollama HTTP {st}: {str(b)[:300]}")
                return b

        if gpu_layers:  # the studio lock keeps clips/stills off the GPU while the text model uses it
            from services import studio_local
            async with studio_local._GLOBAL:
                body = await _go()
        else:
            body = await _go()
        elapsed = time.monotonic() - gen_t0
        content = body["message"]["content"]
        eval_count = body.get("eval_count")
        eval_dur = body.get("eval_duration")
        tok_per_s = (eval_count / (eval_dur / 1e9)) if eval_count and eval_dur else 0
        truncated = body.get("done_reason") == "length"
        print(f"[llm] <- ollama {_model} done in {elapsed:.1f}s "
              f"(response≈{len(content)} chars, eval_count={eval_count}, "
              f"~{tok_per_s:.1f} tok/s, done_reason={body.get('done_reason')}"
              f"{' **HIT num_predict CEILING — response may be truncated/incomplete JSON**' if truncated else ''})",
              flush=True)
        if truncated:
            _save_reply(kind, _model, content, "hit num_predict ceiling")
            # Don't hand truncated content to parse_json — it will fail with a
            # confusing low-level error ("Unterminated string...") that looks like
            # a malformed-response bug rather than what it actually is: the model
            # ran out of budget before finishing. Say that plainly so retries with
            # the same budget aren't mistaken for an Ollama/connectivity problem.
            raise ValueError(
                f"Ollama hit its num_predict ceiling ({bounds['num_predict']} tokens, "
                f"num_ctx={bounds['num_ctx']}) for kind={kind} before finishing valid JSON "
                f"(response was {len(content)} chars). Increase the num_predict/num_ctx bounds "
                f"for kind={kind} in services/llm.py's _GEN_BOUNDS, or reduce input size — "
                "this is a budget problem, not an Ollama/connectivity issue."
            )
        result = parse_json(content)
        await _cache_put(_model, system, prompt, ckind, result)
        return result
    finally:
        sem.release()


# ──────────────────────────── Cloud helpers (fallback) ───────────────────────

def hf_key() -> str:
    from services.keys import get as _get
    return _get("HF_TOKEN")


def stability_key() -> str:
    from services.keys import get as _get
    return _get("STABILITY_API_KEY")


async def _stability_image(prompt: str, out_path, aspect: str = "9:16", model: str = "core") -> bool:
    import httpx
    key = stability_key()
    if not key:
        raise RuntimeError("STABILITY_API_KEY not set")
    endpoint = "core" if model == "core" else "sd3"
    fields = {"prompt": prompt, "output_format": "png", "aspect_ratio": aspect}
    if model != "core":
        fields["model"] = model
    r = await asyncio.to_thread(
        httpx.post,
        f"https://api.stability.ai/v2beta/stable-image/generate/{endpoint}",
        headers={"Authorization": f"Bearer {key}", "Accept": "image/*"},
        files={k: (None, v) for k, v in fields.items()},
        timeout=110)
    if r.status_code == 200 and r.content[:3] in (b"\x89PN", b"\xff\xd8\xff"):
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_bytes(r.content)
        return True
    from services.generation import response_failure
    raise response_failure(r, f"stability-{endpoint}")


async def _hf_json(system: str, prompt: str):
    import httpx
    key = hf_key()
    if not key:
        raise RuntimeError("HF_TOKEN not set")
    hf_model = os.environ.get("HF_TEXT_MODEL", "Qwen/Qwen2.5-72B-Instruct")
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post(
            "https://router.huggingface.co/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": hf_model,
                  "messages": [{"role": "system", "content": system},
                                {"role": "user",   "content": prompt}]})
        r.raise_for_status()
        return parse_json(r.json()["choices"][0]["message"]["content"])


async def _openai_text(key: str, system: str, prompt: str) -> str:
    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=key, timeout=180)
    messages = ([{"role": "system", "content": system}] if system else []) + \
               [{"role": "user", "content": prompt}]
    resp = await client.chat.completions.create(model=_CLOUD_MODEL, messages=messages)
    return resp.choices[0].message.content or ""


# ──────────────────────────── Shared utilities ───────────────────────────────

def estimate_llm_cost(prompt: str, response: str) -> float:
    return len(prompt) / 4 * LLM_IN_PRICE + len(response) / 4 * LLM_OUT_PRICE


def parse_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"```\s*$", "", text).strip()
    text = re.sub(r"<think>[\s\S]*?</think>", "", text).strip()
    m = re.search(r"[\[{]", text)
    if not m:
        raise ValueError("no JSON found in LLM response")
    obj, _ = json.JSONDecoder().raw_decode(text[m.start():])
    return obj


def candidate_keys():
    from services.keys import get as _get
    key = _get("OPENAI_API_KEY")
    return [key] if key else []


# ──────────────────────────── Public API ─────────────────────────────────────

async def ask_json(system: str, prompt: str, session: str = "job",
                   retries: int = 2, prefer_local: bool = False,
                   fast: bool = False, reasoning: bool = False,
                   vision: bool = False, model: str = "") -> dict:
    """Ask the LLM for a JSON response, constrained by a schema keyed on
    session (preferred) or generation kind.

    When OLLAMA_BASE_URL is set, cloud APIs are NEVER called for text.
    When not set, falls through to Gemini → OpenAI → HF.
    """
    last_err = None

    if ollama_url():
        # creative sessions use the writing model (the override in _ollama_json only applies when no model is passed —
        # until 2026-10-22 this always passed the default 8B, so script/cast/director fallbacks never reached it)
        _model = model or ("" if session in CREATIVE_SESSIONS and not vision
                           else _select_model(fast=fast, reasoning=reasoning, vision=vision))
        _kind = "vision" if vision else "reasoning" if reasoning else "fast" if fast else "default"
        loops = 0
        for attempt in range(retries + 1):
            try:
                return await _ollama_json(system, prompt, model=_model,
                                          kind=_kind, session=session, nudge=loops)
            except Exception as exc:
                last_err = exc
                print(f"[llm] ollama {_model} attempt {attempt + 1}/{retries + 1}: "
                      f"{str(exc)[:200]}", flush=True)
                if isinstance(exc, RunawayGeneration) or "num_predict ceiling" in str(exc):
                    # the same settings loop again (3 identical 2-hour attempts, 2026-10-23): one nudged retry only
                    loops += 1
                    if loops > 1:
                        break
                if attempt < retries:
                    await asyncio.sleep(min(4.0, 1.5 ** attempt))
        from services.generation import redact
        raise ValueError(
            f"Ollama LLM failed after {retries + 1} attempts "
            f"(model={_model}, url={ollama_url()}): "
            f"{redact(last_err) or type(last_err).__name__}. "
            "Ensure Ollama is running and the model is pulled."
        )

    from services import gemini

    if gemini.gemini_key():
        for _ in range(retries + 1):
            try:
                return await gemini.chat_json(system, prompt, session, retries=0)
            except Exception as exc:
                last_err = exc
        print(f"[llm] gemini chain failed: {str(last_err)[:120]}", flush=True)

    keys = [k for k in (gemini.openai_key(),) if k]
    for attempt in range(retries + 1):
        for key in keys:
            try:
                msg_text = prompt if attempt == 0 else (
                    prompt + "\n\nCRITICAL: respond with ONLY a single valid JSON object/array."
                               " No markdown, no commentary.")
                txt = await _openai_text(key, system, msg_text)
                return parse_json(txt)
            except Exception as exc:
                last_err = exc
                if not any(w in str(exc).lower() for w in
                           ("budget", "credit", "quota", "rate", "429", "401", "exceeded")):
                    break

    if hf_key():
        try:
            return await _hf_json(system, prompt)
        except Exception as exc:
            last_err = exc

    from services.generation import redact
    raise ValueError(
        f"LLM call failed: {redact(last_err) or type(last_err).__name__}. "
        "Check provider diagnostics and configured text-model quota."
    )


async def ask_json_fast(system: str, prompt: str, session: str = "job",
                        retries: int = 2, model: str = "") -> dict:
    return await ask_json(system, prompt, session=session, retries=retries,
                          fast=True, model=model)


async def ask_json_reasoning(system: str, prompt: str, session: str = "job",
                             retries: int = 2) -> dict:
    return await ask_json(system, prompt, session=session, retries=retries, reasoning=True)
