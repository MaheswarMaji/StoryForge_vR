"""Quota-aware model router.

Preference: best available API with free/paid quota first (fal.ai FLUX/Wan, Replicate, Gemini,
OpenAI) — once a provider is exhausted (circuit breaker) the router automatically falls through
to free open-source models (Kokoro TTS, gTTS) and finally the always-free local pipeline
(procedural frames, Ken Burns motion).
"""
import asyncio
import os

# ─── espeak-ng shim ────────────────────────────────────────────────────────
# espeakng-loader 0.2.4 bundles a libespeak-ng.so built against glibc 2.29+,
# which cannot dlopen on this host (glibc 2.28). The *package* must remain
# importable because kokoro/misaki import it at module load time — so we keep
# it installed but override its path resolution to point at the system
# library before anything else imports misaki/phonemizer.
try:
    import espeakng_loader as _espeakng_loader
    _SYSTEM_ESPEAK_LIB  = "/lib64/libespeak-ng.so.1"
    _SYSTEM_ESPEAK_DATA = "/usr/share/espeak-ng-data"
    _espeakng_loader.get_library_path = lambda: _SYSTEM_ESPEAK_LIB
    _espeakng_loader.get_data_path    = lambda: _SYSTEM_ESPEAK_DATA
    for _attr in ("get_library_path", "library_path", "get_espeak_library_path"):
        if hasattr(_espeakng_loader, _attr):
            setattr(_espeakng_loader, _attr, lambda: _SYSTEM_ESPEAK_LIB)
    for _attr in ("get_data_path", "data_path"):
        if hasattr(_espeakng_loader, _attr):
            setattr(_espeakng_loader, _attr, lambda: _SYSTEM_ESPEAK_DATA)
    os.environ.setdefault("PHONEMIZER_ESPEAK_LIBRARY", _SYSTEM_ESPEAK_LIB)
    os.environ.setdefault("PHONEMIZER_ESPEAK_PATH", _SYSTEM_ESPEAK_DATA)
except ImportError:
    os.environ.setdefault("PHONEMIZER_ESPEAK_LIBRARY", "/lib64/libespeak-ng.so.1")
    os.environ.setdefault("PHONEMIZER_ESPEAK_PATH", "/usr/share/espeak-ng-data")


import time
from pathlib import Path

HEALTH = {}
COOLDOWN = 900  # seconds a provider is benched after repeated failures


def _fail(provider: str):
    h = HEALTH.setdefault(provider, {"fails": 0, "until": 0})
    h["fails"] += 1
    if h["fails"] >= 3:
        h["until"] = time.time() + COOLDOWN
        print(f"[router] {provider} benched for {COOLDOWN}s after {h['fails']} failures", flush=True)


class NotApplicable(RuntimeError):
    """The provider cannot serve THIS request (language, voice): skip it without counting a health failure."""


def _ok(provider: str):
    HEALTH[provider] = {"fails": 0, "until": 0}


def available(provider: str) -> bool:
    h = HEALTH.get(provider)
    return not h or time.time() >= h.get("until", 0)


def _key(name: str) -> str:
    from services.keys import get as _keys_get
    return _keys_get(name)


def chain(kind: str) -> list:
    if kind == 'tts':
        from services.tts_defaults import LOCAL_TTS_CHAIN
        return list(LOCAL_TTS_CHAIN)
    order = {
        "image": os.environ.get("IMAGE_PROVIDER_ORDER",
                                "openai,stability,hf_flux,fal_flux,replicate_flux,gemini,qwen_local,pexels,procedural"),
        "video": os.environ.get("VIDEO_PROVIDER_ORDER", "gemini_veo,replicate_wan,fal_wan,pexels_video,kenburns"),
    }
    return [p.strip() for p in order[kind].split(",") if p.strip()]


def status() -> dict:
    return {
        "tts_chain": chain("tts"),
        "image_chain": chain("image"),
        "video_chain": chain("video"),
        "providers": {
            "fal_flux": {"key": bool(_key("FAL_KEY")), "healthy": available("fal_flux")},
            "fal_wan": {"key": bool(_key("FAL_KEY")), "healthy": available("fal_wan")},
            "replicate": {"key": bool(_key("REPLICATE_API_TOKEN")), "healthy": available("replicate")},
            "gemini_veo": {"key": bool(_key("GEMINI_API_KEY")), "healthy": available("gemini_veo")},
            "hf_flux": {"key": bool(_key("HF_TOKEN")), "healthy": available("hf_flux")},
            "stability": {"key": bool(_key("STABILITY_API_KEY")), "healthy": available("stability")},
            "gemini": {"key": bool(_key("GEMINI_API_KEY")), "healthy": available("gemini")},
            "openai": {"key": bool(_key("OPENAI_API_KEY")), "healthy": available("openai")},
            "kokoro": {"key": True, "healthy": available("kokoro")},
            "xtts": {"key": True, "healthy": available("xtts")},
            "gtts": {"key": True, "healthy": available("gtts")},
            "procedural": {"key": True, "healthy": True},
            "kenburns": {"key": True, "healthy": True},
            "qwen_local": {"key": True, "healthy": available("qwen_local"), "capable": _qwen_capable()},
            "pexels": {"key": bool(_key("PEXELS_API_KEY")), "healthy": True},
            "pexels_video": {"key": bool(_key("PEXELS_API_KEY")), "healthy": True},
        },
        "notes": "Narration defaults to Kokoro → XTTS → gTTS. Gemini TTS runs only when a gemini: voice is explicitly selected in Channels. Expressive narration does not enable cloud TTS. gTTS requires internet, but not Gemini. Media Engines controls images/video independently; Ken Burns is local motion, not generative video.",
    }


# ---------------- TTS ----------------
KOKORO_LANGS = {"hi", "en"}
KOKORO_VOICES = {"hi": "hf_alpha", "en": "af_heart"}
KOKORO_ALL = {"hf_alpha", "hf_beta", "af_heart", "af_bella", "af_nicole", "af_sky",
              "am_adam", "am_michael", "am_echo", "hm_omega", "hm_psi"}
XTTS_LANGS = {"hi", "en"}
_xtts_model = None
_pipes = {}

# kokoro's KPipeline objects (_pipes, keyed by language) and the single global
# _xtts_model are each ONE shared model instance reused across every call.
# Raising SEGMENT_CONCURRENCY made multiple segments call synthesize_voice()
# at the same time, each dispatched to its own OS thread via asyncio.to_thread —
# so several threads now drive the SAME shared model object concurrently.
# Neither model was built for concurrent multi-thread inference (mutable
# internal buffers/generators), so this raced and threw exceptions, which is
# why kokoro AND xtts both got benched together right after that change.
# Mirrors the existing pattern for other shared, non-parallel-safe CPU
# resources in this codebase (see _ollama_semaphore in services/llm.py):
# serialize actual model inference to 1-at-a-time instead of trying to make
# the models thread-safe. Voice/image concurrency across segments is
# untouched — this only serializes the local-TTS inference step itself.
#
# IMPORTANT: a lock with no timeout just relocates the original hang — instead
# of one segment's thread getting stuck, ONE stuck call now holds the lock and
# freezes every other segment's voice generation behind it too (this is what
# produced the "stuck after segment 4" repeat: the fix above serialized kokoro/
# xtts, but a stall inside the locked section had nothing bounding it). Every
# acquisition below is paired with asyncio.wait_for so a stall inside the lock
# can never wedge the whole render again — it surfaces as a normal provider
# failure and the lock is released (`async with` releases on the TimeoutError
# too), even though the leaked background thread keeps running.
_LOCAL_TTS_LOCK = asyncio.Lock()
LOCAL_TTS_TIMEOUT = float(os.environ.get("LOCAL_TTS_TIMEOUT_SECONDS", "120"))
KOKORO_THREADS = int(os.environ.get("KOKORO_THREADS", "8"))


HUMANIZE_PROVIDERS = {"kokoro", "xtts", "gtts", "openai"}


async def tts(text: str, voice_spec: str, lang_hint: str, out_path: Path,
              direction: str = None, expressive: bool = False, speed: float = 1.0) -> dict:
    from services import gemini, generation
    from services.tts_defaults import narration_chain
    from services.media import ffprobe_duration, humanize_audio

    out_path.parent.mkdir(parents=True, exist_ok=True)
    Path(str(out_path) + ".words.json").unlink(missing_ok=True)  # only the provider that writes this take may time captions
    lang = (lang_hint or "hi").split("-")[0]

    async def finish(provider: str, dur: float) -> dict:
        # local/free voices get prosody post-processing so they stop sounding monotonic
        if provider in HUMANIZE_PROVIDERS and expressive and direction:
            dur = await humanize_audio(out_path, out_path, direction, speed=speed)
        return {"provider": provider, "duration": dur}

    errors = []
    for provider in narration_chain(voice_spec):
        if not available(provider):
            continue
        try:
            if provider == "gemini":
                if not (voice_spec or "").startswith("gemini:") or not gemini.gemini_key():
                    raise NotApplicable("gemini tts not applicable")
                dur = await gemini.tts(text, voice_spec.split(":", 1)[1] or "Kore", out_path,
                                       direction=direction if expressive else None)
                _ok(provider)
                return {"provider": provider, "duration": dur}

            if provider == "kokoro":
                if lang not in KOKORO_LANGS:
                    raise NotApplicable(f"kokoro lacks lang {lang}")
                spec_voice = ((voice_spec or "").split(":", 1)[1] if (voice_spec or "").startswith("kokoro:") else
                              kokoro_for_edge(voice_spec, lang).split(":", 1)[1] if (voice_spec or "").startswith("edge:") else "")
                voice = spec_voice if spec_voice in KOKORO_ALL else KOKORO_VOICES.get(lang, "af_heart")
                dur = await _kokoro(text, voice, out_path)
                _ok(provider)
                return await finish(provider, dur)

            if provider == "xtts":
                if lang not in XTTS_LANGS:
                    raise NotApplicable(f"xtts lacks lang {lang}")
                dur = await _xtts(text, lang, out_path)
                _ok(provider)
                return await finish(provider, dur)

            if provider == "edge":
                if not edge_enabled():
                    raise NotApplicable("Edge voices are switched off (EDGE_TTS_ENABLED=false)")
                dur = await _edge(text, voice_spec.split(":", 1)[1], lang, out_path, speed)
                _ok(provider)
                return {"provider": provider, "duration": dur}

            if provider == "clone":
                if lang not in XTTS_LANGS:
                    raise NotApplicable(f"cloned voices speak Hindi/English only, not {lang}")
                dur = await _xtts(text, lang, out_path, speaker_wav=await _clone_sample(voice_spec.split(":", 1)[1]))
                _ok(provider)
                return await finish(provider, dur)

            if provider == "gtts":
                from services.media import gtts_tts
                dur = await gtts_tts(text, lang, out_path)
                _ok(provider)
                return await finish(provider, dur)

            if provider == "openai":
                from services.media import openai_tts
                dur = await openai_tts(text, voice_spec.removeprefix('openai:'), out_path)
                _ok(provider)
                return await finish(provider, dur)
        except NotApplicable as e:
            errors.append(f"{provider}: {e}")
        except Exception as e:
            _fail(provider)
            out_path.unlink(missing_ok=True)  # a failed engine must not leave a partial/empty file (read as "voiced")
            event = await generation.record_event('voice', provider, 'failed', error=e)
            errors.append(f"{provider}: {event['message']}")

    out_path.unlink(missing_ok=True)
    raise generation.ProviderFailure('Voice generation failed — ' + '\n'.join(errors), code='TTS_GENERATION_FAILED')


async def _kokoro(text: str, voice: str, out_path: Path) -> float:
    import numpy as np
    import soundfile as sf

    def run():
        # bounded threads (2026-11-07): under the shared server's load (load average 80-120 on 64 cores) the default
        # 64 torch threads thrashed — 70 s for one sentence, renders failed "no result after 180s"; 8 threads: 1.8 s
        import torch
        torch.set_num_threads(KOKORO_THREADS)
        from kokoro import KPipeline
        # KPipeline wants a SINGLE-LETTER code ('a'=American English, 'h'=Hindi),
        # NOT the two-letter ISO. Passing 'hi'/'en' raises inside KPipeline, which
        # was why kokoro failed immediately on every segment.
        lang = "hi" if voice.startswith(("h", "hm_", "hf_")) else "en"
        code = {"hi": "h", "en": "a"}[lang]
        if lang not in _pipes:
            _pipes[lang] = KPipeline(lang_code=code, repo_id="hexgrad/Kokoro-82M")
        audio = [out for _, _, out in _pipes[lang](text[:900], voice=voice)]
        if not audio:
            raise RuntimeError("kokoro returned no audio")
        sf.write(str(out_path), np.concatenate(audio), 24000)

    # Serialize: _pipes[lang] is one shared KPipeline reused by every caller.
    # wait_for bounds it — see LOCAL_TTS_TIMEOUT note above _LOCAL_TTS_LOCK.
    async with _LOCAL_TTS_LOCK:
        try:
            await asyncio.wait_for(asyncio.to_thread(run), timeout=LOCAL_TTS_TIMEOUT)
        except asyncio.TimeoutError:
            raise RuntimeError(f"kokoro: no result after {LOCAL_TTS_TIMEOUT:.0f}s (stalled, not a normal failure)")
    from services.media import ffprobe_duration
    return ffprobe_duration(out_path)


async def _xtts(text: str, lang: str, out_path: Path, speaker_wav: str = None) -> float:
    """XTTS v2 (Coqui, CPU) in its own env via the persistent worker (services/xtts_worker): the API env's transformers
    cannot import Coqui TTS. speaker_wav = a cloned voice sample."""
    from services import xtts_worker
    from services.media import ffprobe_duration, run_ffmpeg

    wav = out_path.with_name(out_path.stem + ".xtts.wav")
    speaker = None if speaker_wav else ("Damien Black" if lang == "hi" else "Ana Florence")
    await xtts_worker.synthesize(" ".join(str(text).split())[:800], lang, wav, speaker_wav=speaker_wav, speaker=speaker)
    try:
        await run_ffmpeg("ffmpeg", "-y", "-i", str(wav), "-ar", "44100", "-ac", "2", str(out_path))
    finally:
        wav.unlink(missing_ok=True)
    return ffprobe_duration(out_path)


async def _clone_sample(voice_id: str) -> str:
    from db import db
    v = await db.voices.find_one({"_id": voice_id, "status": "ready"})
    if not v or not Path(v.get("path", "")).exists():
        raise NotApplicable("cloned voice not found (deleted?)")
    return v["path"]


# Edge (Microsoft neural voices): free, no key, good Indian-language coverage. Unofficial endpoint, so it runs only for an
# explicitly selected edge: voice and falls back to the local chain. Word boundaries feed exact caption timing.
EDGE_VOICES = {
    "hi": ["hi-IN-SwaraNeural", "hi-IN-MadhurNeural"], "en": ["en-IN-NeerjaNeural", "en-IN-PrabhatNeural"],
    "bn": ["bn-IN-TanishaaNeural", "bn-IN-BashkarNeural"], "ta": ["ta-IN-PallaviNeural", "ta-IN-ValluvarNeural"],
    "te": ["te-IN-ShrutiNeural", "te-IN-MohanNeural"], "mr": ["mr-IN-AarohiNeural", "mr-IN-ManoharNeural"],
    "gu": ["gu-IN-DhwaniNeural", "gu-IN-NiranjanNeural"], "kn": ["kn-IN-SapnaNeural", "kn-IN-GaganNeural"],
    "ml": ["ml-IN-SobhanaNeural", "ml-IN-MidhunNeural"], "ur": ["ur-IN-GulNeural", "ur-IN-SalmanNeural"],
}
EDGE_TIMEOUT = float(os.environ.get("EDGE_TTS_TIMEOUT_SECONDS", "60"))


def kokoro_for_edge(spec: str, lang: str) -> str:
    """The local voice of the same gender as an Edge voice (EDGE_VOICES: index 0 female, 1 male) — a narrator must
    not change gender mid-video when one scene falls back (Nahusha 2026-10-21: a male video got a female scene)."""
    name = (spec.split(":", 1)[1] if ":" in spec else spec).split("@")[0]
    male = any(len(v) > 1 and v[1] == name for v in EDGE_VOICES.values())
    if lang == "hi":
        return "kokoro:hm_omega" if male else "kokoro:hf_alpha"
    return "kokoro:am_michael" if male else "kokoro:af_heart"


def edge_enabled() -> bool:
    return os.environ.get("EDGE_TTS_ENABLED", "true").strip().lower() in ("1", "true", "yes")


_EDGE_PROBE = {"at": 0.0, "ok": None}


def edge_reachable(max_age: float = 600) -> bool:
    """One real TLS handshake with Edge (as health.py's check), cached for max_age seconds. The network's transparent
    proxy blocked Edge for weeks (2026-10-26 →): a render decides its narrator ONCE from this instead of failing scene
    by scene (owner 2026-11-07: "permanent solution to the voice issue")."""
    import socket
    import ssl
    if _EDGE_PROBE["ok"] is not None and time.time() - _EDGE_PROBE["at"] < max_age:
        return _EDGE_PROBE["ok"]
    ok = False
    if edge_enabled():
        try:
            with socket.create_connection(("speech.platform.bing.com", 443), timeout=8) as raw:
                with ssl.create_default_context().wrap_socket(raw, server_hostname="speech.platform.bing.com"):
                    ok = True
        except Exception:
            ok = False
    _EDGE_PROBE.update(at=time.time(), ok=ok)
    return ok


def _boundary_times(text: str, marks: list) -> list:
    """Per whitespace word [(start, end)] from Edge word boundaries (which may split or merge words)."""
    words = text.split()
    starts, pos = [], 0
    for w in words:
        pos = text.find(w, pos)
        starts.append(pos)
        pos += len(w)
    span = [None] * len(words)
    cursor = 0
    for m in marks:
        at = text.find(m["text"], cursor)
        if at < 0:
            continue
        cursor = at + len(m["text"])
        wi = max(i for i, s0 in enumerate(starts) if s0 <= at) if starts and starts[0] <= at else 0
        a, b = m["offset"] / 1e7, (m["offset"] + m["duration"]) / 1e7
        span[wi] = (min(a, span[wi][0]), max(b, span[wi][1])) if span[wi] else (a, b)
    for i in range(len(span)):  # words with no boundary (punctuation runs) borrow their neighbours' edges
        if span[i] is None:
            prev = next((span[j][1] for j in range(i - 1, -1, -1) if span[j]), 0.0)
            nxt = next((span[j][0] for j in range(i + 1, len(span)) if span[j]), prev + 0.3)
            span[i] = (prev, max(prev + 0.05, nxt))
    return [(round(a, 3), round(b, 3)) for a, b in span]


async def _edge(text: str, voice: str, lang: str, out_path: Path, speed: float = 1.0) -> float:
    import json as _json
    import edge_tts
    from services.media import ffprobe_duration

    tweak = {}
    if voice and "@" in voice:  # per-character colour: "hi-IN-MadhurNeural@pitch=-12Hz,rate=-8%"
        voice, raw = voice.split("@", 1)
        tweak = dict(kv.split("=", 1) for kv in raw.split(",") if "=" in kv)
    if not voice or "Neural" not in voice:
        voice = (EDGE_VOICES.get(lang) or EDGE_VOICES["en"])[0]
    rate = int(round((max(0.5, min(2.0, float(speed or 1.0))) - 1.0) * 100))
    if tweak.get("rate"):
        rate += int(str(tweak["rate"]).rstrip("%"))
    comm = edge_tts.Communicate(text[:3000], voice, rate=f"{rate:+d}%", pitch=tweak.get("pitch", "+0Hz"),
                                boundary="WordBoundary")
    marks, tmp = [], out_path.with_name(out_path.stem + ".edge.mp3")

    async def run():
        with open(tmp, "wb") as fh:
            async for ch in comm.stream():
                if ch["type"] == "audio":
                    fh.write(ch["data"])
                elif ch["type"] == "WordBoundary":
                    marks.append(ch)

    try:
        await asyncio.wait_for(run(), timeout=EDGE_TIMEOUT)
        if not tmp.exists() or tmp.stat().st_size < 1000:
            raise RuntimeError("edge returned no audio")
        tmp.replace(out_path)
    finally:
        tmp.unlink(missing_ok=True)
    dur = ffprobe_duration(out_path)
    if marks:
        Path(str(out_path) + ".words.json").write_text(_json.dumps(
            {"text": text, "times": _boundary_times(text, marks), "src_duration": dur}, ensure_ascii=False))
    return dur


# ---------------- IMAGE ----------------
def _qwen_capable() -> bool:
    """Qwen-Image-2512 is a 20B MMDiT model — needs a CUDA GPU or ~40GB+ free RAM (bf16)."""
    if (os.environ.get("ENABLE_QWEN_LOCAL", "1") != "1"):
        return False
    try:
        import psutil
        import torch
        if torch.cuda.is_available():
            return True
        return psutil.virtual_memory().available > 40 * 1024 ** 3
    except Exception:
        return False


async def _qwen_image(prompt: str, ref_image: Path = None) -> bytes:
    global _qwen_pipe
    if not _qwen_capable():
        raise RuntimeError("qwen_local: host not capable (needs CUDA GPU or ~40GB free RAM for the "
                           "20B model) — falling through; set ENABLE_QWEN_LOCAL=0 to silence")

    def run():
        global _qwen_pipe
        import io

        import torch
        from diffusers import DiffusionPipeline
        if _qwen_pipe is None:
            model = os.environ.get("QWEN_IMAGE_MODEL", "Qwen/Qwen-Image-2512")
            print(f"[router] loading {model} locally (one-time heavy download)…", flush=True)
            _qwen_pipe = DiffusionPipeline.from_pretrained(model, torch_dtype=torch.bfloat16)
            _qwen_pipe.enable_model_cpu_offload()
        img = _qwen_pipe(prompt[:1800], height=1344, width=768,
                         num_inference_steps=40, guidance_scale=4.0).images[0]
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    return await asyncio.to_thread(run)


async def _hf_image(prompt: str) -> bytes:
    """Hugging Face free inference — FLUX.1-schnell (free tier, needs HF_TOKEN)."""
    token = _key("HF_TOKEN")
    if not token:
        raise RuntimeError("HF_TOKEN not set (add it in Settings → API Keys)")
    import httpx

    model = os.environ.get("HF_IMAGE_MODEL", "black-forest-labs/FLUX.1-schnell")
    urls = [f"https://router.huggingface.co/hf-inference/models/{model}",
            f"https://api-inference.huggingface.co/models/{model}"]
    last = None
    async with httpx.AsyncClient(timeout=120) as client:
        for url in urls:
            r = await client.post(url, headers={"Authorization": f"Bearer {token}"},
                                  json={"inputs": prompt})
            if r.status_code == 200 and r.content[:3] in (b"\x89PN", b"\xff\xd8\xff"):
                return r.content
            last = f"{r.status_code} {r.text[:100]}"
    raise RuntimeError(f"hf flux failed: {last}")


async def _pexels_video(prompt: str) -> bytes:
    import tempfile
    from pathlib import Path as _P

    from services import pexels
    tmp = _P(tempfile.gettempdir()) / f"pxv-{abs(hash(prompt)) % 99999}.mp4"
    ok = await pexels.fetch_video(prompt, tmp)
    if not ok:
        raise RuntimeError("pexels video: no match")
    return tmp.read_bytes()


async def _veo_video(prompt: str, duration: float, ref_image: Path = None) -> bytes:
    """Gemini API Veo (paid tier) — LRO submit + poll + download; falls through on quota errors."""
    import httpx

    key = _key("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY not set")
    base = "https://generativelanguage.googleapis.com/v1beta"
    headers = {"x-goog-api-key": key}
    models = ["veo-3.1-fast-generate-preview"]
    last = None
    async with httpx.AsyncClient(timeout=120) as client:
        for model in models:
            try:
                import base64
                from services.generation import response_failure, ProviderFailure
                instance = {'prompt': prompt}
                if ref_image and Path(ref_image).exists():
                    instance['image'] = {'bytesBase64Encoded': base64.b64encode(Path(ref_image).read_bytes()).decode(), 'mimeType': 'image/png'}
                r = await client.post(
                    f"{base}/models/{model}:predictLongRunning", headers=headers,
                    json={"instances": [instance],
                          "parameters": {"sampleCount": 1, "aspectRatio": "9:16"}})
                if r.status_code >= 400:
                    raise response_failure(r, model)
                op = r.json().get("name")
                if not op:
                    raise RuntimeError("no operation name")
                for _ in range(80):
                    s = await client.get(f"{base}/{op}", headers=headers)
                    if s.status_code >= 400:
                        raise response_failure(s, model)
                    d = s.json()
                    if d.get("error"):
                        raise ProviderFailure(str(d['error']), model=model, code='VEO_OPERATION_FAILED')
                    if d.get("done"):
                        uri = (d.get("response", {}).get("generateVideoResponse", {})
                               .get("generatedSamples") or [{}])[0].get("video", {}).get("uri")
                        if not uri:
                            raise RuntimeError("veo: no video uri")
                        from urllib.parse import urlparse
                        parsed = urlparse(uri)
                        if parsed.scheme != 'https' or not (parsed.hostname or '').endswith('.googleapis.com'):
                            raise ProviderFailure('Unexpected Veo download host; key was not sent.', code='UNTRUSTED_DOWNLOAD')
                        dl = await client.get(uri, headers=headers, timeout=300, follow_redirects=False)
                        dl.raise_for_status()
                        return dl.content
                    await asyncio.sleep(8)
                raise RuntimeError("veo timeout")
            except Exception:
                raise
    raise RuntimeError(f"veo exhausted: {last}")


async def image(prompt: str, out_path: Path, ref_image: Path = None, session: str = "img",
                query_hint: str = None, require_reference: bool = False,
                quality_required: bool = False, segment_index: int = None) -> dict:
    from services import imagegen, gemini, generation
    from job_queue import JobCancelled
    selected = await generation.resolve('image', segment_index)
    providers = ['gemini'] if selected == 'auto' else [selected]
    errors = []
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for provider in providers:
        try:
            if require_reference and (not ref_image or not Path(ref_image).exists()):
                raise generation.ProviderFailure('An approved character reference is required before this frame can be generated.', code='REFERENCE_MISSING')
            if require_reference and provider not in ('gemini', 'studio'):
                raise generation.ProviderFailure(f'{provider} cannot edit reference images in this app. Select Gemini or Studio to preserve identity.', code='REFERENCE_UNSUPPORTED')
            if provider == 'studio':
                from services.studio import generate
                result = await generate('image', prompt, out_path, await generation.settings(), ref_image, segment_index)
            elif provider == 'gemini':
                out_path.write_bytes(await gemini.gen_image(prompt, imagegen._ref_bytes(ref_image)))
                result = {'provider': 'gemini', 'ai': True}
            elif provider == 'openai':
                if not gemini.openai_key():
                    raise generation.ProviderFailure('OPENAI_API_KEY is not configured', code='NOT_CONFIGURED')
                await asyncio.wait_for(imagegen._gen_openai_image(gemini.openai_key(), prompt, out_path), timeout=240)
                result = {'provider': 'openai', 'ai': True}
            elif provider == 'stability':
                from services.llm import _stability_image
                if not await _stability_image(prompt, out_path):
                    raise generation.ProviderFailure('Stability returned no image. Check key and billing.', code='NO_IMAGE')
                result = {'provider': 'stability', 'ai': True}
            elif provider in ('fal_flux', 'replicate_flux', 'hf_flux'):
                fn = {'fal_flux': _fal_image, 'replicate_flux': _replicate_image, 'hf_flux': _hf_image}[provider]
                out_path.write_bytes(await fn(prompt))
                result = {'provider': provider, 'ai': True}
            else:
                raise generation.ProviderFailure(f'Unsupported image engine: {provider}', code='UNSUPPORTED_ENGINE')
            await generation.record_event('image', provider, 'succeeded', 'Image generated with the selected engine.', segment=segment_index)
            return result
        except JobCancelled:
            raise
        except Exception as error:
            event = await generation.record_event('image', provider, 'failed', error=error, segment=segment_index)
            errors.append(f"{provider}: {event['code']} {event['message']} {event['action']}")
    raise generation.ProviderFailure('Image generation failed — ' + '\n'.join(errors), code='IMAGE_GENERATION_FAILED')


async def _fal_image(prompt: str) -> bytes:
    key = _key("FAL_KEY")
    if not key:
        raise RuntimeError("FAL_KEY not set")
    import httpx

    # FLUX first, then open-source SD endpoints (SD 3.5, SDXL, Juggernaut XL)
    endpoints = [e.strip() for e in os.environ.get(
        "FAL_IMAGE_ENDPOINTS",
        "fal-ai/flux/schnell,fal-ai/stable-diffusion-3.5-large,fal-ai/fast-sdxl,fal-ai/juggernaut-xl-v9"
    ).split(",") if e.strip()]
    last = None
    async with httpx.AsyncClient(timeout=240) as client:
        for endpoint in endpoints:
            try:
                r = await client.post(
                    f"https://queue.fal.run/{endpoint}",
                    headers={"Authorization": f"Key {key}", "Content-Type": "application/json"},
                    json={"prompt": prompt, "num_images": 1,
                          "image_size": {"width": 768, "height": 1344}},
                )
                r.raise_for_status()
                sub = r.json()
                for _ in range(90):
                    s = await client.get(sub["status_url"], headers={"Authorization": f"Key {key}"})
                    st = s.json().get("status", "").upper()
                    if st in ("COMPLETED", "OK"):
                        res = await client.get(sub["response_url"], headers={"Authorization": f"Key {key}"})
                        res.raise_for_status()
                        out = res.json()
                        url = (out.get("images") or [{}])[0].get("url")
                        if not url:
                            raise RuntimeError("no image url in fal response")
                        img = await client.get(url)
                        return img.content
                    if st in ("FAILED", "ERROR", "CANCELLED"):
                        raise RuntimeError(f"fal {endpoint} failed: {st}")
                    await asyncio.sleep(3)
                raise RuntimeError("fal timeout")
            except httpx.HTTPStatusError as e:
                last = f"{endpoint}: {e.response.status_code}"
                continue  # try next open-source endpoint
            except Exception as e:
                last = f"{endpoint}: {str(e)[:90]}"
                continue
    raise RuntimeError(f"fal image endpoints exhausted: {last}")


async def _replicate_image(prompt: str) -> bytes:
    token = _key("REPLICATE_API_TOKEN")
    if not token:
        raise RuntimeError("REPLICATE_API_TOKEN not set")
    import httpx

    model = os.environ.get("REPLICATE_IMAGE_MODEL", "black-forest-labs/flux-schnell")
    async with httpx.AsyncClient(timeout=300) as client:
        r = await client.post(
            f"https://api.replicate.com/v1/models/{model}/predictions",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"input": {"prompt": prompt, "aspect_ratio": "9:16", "output_format": "png"}},
        )
        r.raise_for_status()
        job = r.json()
        for _ in range(100):
            u = job["urls"]["get"]
            s = await client.get(u, headers={"Authorization": f"Bearer {token}"})
            job = s.json()
            if job.get("status") == "succeeded":
                out = job.get("output") or []
                if not out:
                    raise RuntimeError("replicate: no output")
                img = await client.get(out[0])
                return img.content
            if job.get("status") in ("failed", "canceled"):
                raise RuntimeError(f"replicate failed: {str(job.get('error'))[:120]}")
            await asyncio.sleep(3)
    raise RuntimeError("replicate timeout")


# ---------------- VIDEO ----------------
async def video(prompt: str, ref_image: Path, out_path: Path, duration: float = 10.0,
                preserve_reference: bool = False, segment_index: int = None) -> dict:
    from services import generation
    from job_queue import JobCancelled
    selected = await generation.resolve('video', segment_index)
    providers = ['gemini_veo', 'kenburns'] if selected == 'auto' else [selected]
    errors = []
    for provider in providers:
        try:
            if preserve_reference and (not ref_image or not Path(ref_image).exists()):
                raise generation.ProviderFailure('Approved scene image is missing.', code='REFERENCE_MISSING')
            if provider == 'kenburns':
                result = {'provider': 'kenburns', 'continuity_locked': True}
            elif provider == 'studio':
                from services.studio import generate
                result = await generate('video', prompt, out_path, await generation.settings(), ref_image, segment_index, duration)
            elif provider == 'gemini_veo':
                data = await _veo_video(prompt, duration, ref_image)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(data)
                result = {'provider': 'gemini_veo'}
            else:
                raise generation.ProviderFailure(f'Unsupported video engine: {provider}', code='UNSUPPORTED_ENGINE')
            await generation.record_event('video', provider, 'succeeded', 'Selected video engine completed.' if provider != 'kenburns' else 'Using local Ken Burns motion (not generative AI).', segment=segment_index)
            return result
        except JobCancelled:
            raise
        except Exception as error:
            event = await generation.record_event('video', provider, 'failed', error=error, segment=segment_index)
            errors.append(f"{provider}: {event['code']} {event['message']} {event['action']}")
    raise generation.ProviderFailure('Video generation failed — ' + '\n'.join(errors), code='VIDEO_GENERATION_FAILED')


async def _fal_video(prompt: str, duration: float) -> bytes:
    key = _key("FAL_KEY")
    if not key:
        raise RuntimeError("FAL_KEY not set")
    import httpx

    endpoints = [e.strip() for e in os.environ.get(
        "FAL_VIDEO_ENDPOINTS", "fal-ai/wan-t2v,fal-ai/cogvideox-5b").split(",") if e.strip()]
    last = None
    async with httpx.AsyncClient(timeout=120) as client:
        for endpoint in endpoints:
            try:
                r = await client.post(
                    f"https://queue.fal.run/{endpoint}",
                    headers={"Authorization": f"Key {key}", "Content-Type": "application/json"},
                    json={"prompt": prompt[:1800]},
                )
                r.raise_for_status()
                sub = r.json()
                for _ in range(240):
                    s = await client.get(sub["status_url"], headers={"Authorization": f"Key {key}"})
                    st = s.json().get("status", "").upper()
                    if st in ("COMPLETED", "OK"):
                        res = await client.get(sub["response_url"], headers={"Authorization": f"Key {key}"})
                        res.raise_for_status()
                        out = res.json()
                        url = (out.get("video") or {}).get("url")
                        if not url:
                            raise RuntimeError("fal video: no video url")
                        vid = await client.get(url, timeout=300)
                        return vid.content
                    if st in ("FAILED", "ERROR", "CANCELLED"):
                        raise RuntimeError(f"fal {endpoint} failed: {st}")
                    await asyncio.sleep(4)
                raise RuntimeError("fal video timeout")
            except httpx.HTTPStatusError as e:
                last = f"{endpoint}: {e.response.status_code}"
                continue
            except Exception as e:
                last = f"{endpoint}: {str(e)[:90]}"
                continue
    raise RuntimeError(f"fal video endpoints exhausted: {last}")


async def _replicate_video(prompt: str, duration: float) -> bytes:
    token = _key("REPLICATE_API_TOKEN")
    if not token:
        raise RuntimeError("REPLICATE_API_TOKEN not set")
    import httpx

    model = os.environ.get("REPLICATE_VIDEO_MODEL", "wan-video/wan-2.1-1.3b")
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post(
            f"https://api.replicate.com/v1/models/{model}/predictions",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"input": {"prompt": prompt[:1800]}},
        )
        r.raise_for_status()
        job = r.json()
        for _ in range(240):
            s = await client.get(job["urls"]["get"], headers={"Authorization": f"Bearer {token}"})
            job = s.json()
            if job.get("status") == "succeeded":
                out = job.get("output") or []
                if not out:
                    raise RuntimeError("replicate: no output")
                vid = await client.get(out[0], timeout=300)
                return vid.content
            if job.get("status") in ("failed", "canceled"):
                raise RuntimeError(f"replicate failed: {str(job.get('error'))[:120]}")
            await asyncio.sleep(4)
    raise RuntimeError("replicate timeout")
