"""Cloud image-to-video for clip mode (fal.ai): MiniMax H3, Wan 3.0, Kling 3 Pro, Seedance 2.5.

Every model gets the scene's APPROVED still as its first frame (character consistency comes from the image, as with
the studio models) and is asked for the scene's full length, so clips need no slow-down or held last frame.
Generated audio is always off: StoryForge lays its own narration and music.

Keys: the story owner's own FAL_KEY (Settings -> API keys) is used when present. Otherwise the operator's platform key
(PLATFORM_FAL_KEY, else FAL_KEY from the process environment) when CLOUD_CLIPS_PLATFORM=true; the owner then pays in
tokens per second of video (pricing.py). Endpoint ids / prices checked against fal.ai on 2026-10-19.
"""
import asyncio
import base64
import io
import math
import os
from pathlib import Path

import httpx

# usd_per_s at the resolution we request; dur = (min, max) seconds the endpoint accepts
MODELS = {
    "minimax_h3": {"label": "MiniMax H3 (Hailuo)", "endpoint": "minimax/h3/image-to-video", "usd_per_s": 0.06, "dur": (5, 15),
                   "note": "Cheapest; strong motion and faces"},
    "wan3": {"label": "Wan 3.0", "endpoint": "alibaba/wan-3.0/image-to-video", "usd_per_s": 0.10, "dur": (2, 30),
             "note": "Good value; follows the first frame closely"},
    "kling3": {"label": "Kling 3 Pro", "endpoint": "fal-ai/kling-video/v3/pro/image-to-video", "usd_per_s": 0.112,
               "dur": (3, 15), "note": "Cinematic camera work"},
    "seedance25": {"label": "Seedance 2.5", "endpoint": "bytedance/seedance-2.5/image-to-video", "usd_per_s": 0.4730,
                   "dur": (4, 30), "note": "Premium quality, highest price"},
}
DEFAULT_MODEL = "minimax_h3"
POLL_S, TIMEOUT_S = 6, 1200


def model_id(name: str) -> str:
    return name if name in MODELS else DEFAULT_MODEL


def seconds_for(model: str, dur: float) -> int:
    lo, hi = MODELS[model_id(model)]["dur"]
    return max(lo, min(hi, math.ceil(dur)))


def platform_enabled() -> bool:
    return os.environ.get("CLOUD_CLIPS_PLATFORM", "true").strip().lower() in ("1", "true", "yes")


def platform_key() -> str:
    return (os.environ.get("PLATFORM_FAL_KEY") or os.environ.get("FAL_KEY") or "").strip()


def resolve_key(owner_vault: dict) -> tuple:
    """(key, source) — the owner's own key first, else the platform key when enabled, else ("", "")."""
    own = (owner_vault or {}).get("FAL_KEY", "").strip()
    if own:
        return own, "user"
    if platform_enabled() and platform_key():
        return platform_key(), "platform"
    return "", ""


def _image_data_uri(frame: Path) -> str:
    """JPEG data URI (the approved still; ~300 KB instead of a multi-MB PNG)."""
    from PIL import Image
    with Image.open(frame) as im:
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=93)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _payload(model: str, image: str, prompt: str, seconds: int, seed: int) -> dict:
    if model == "minimax_h3":
        return {"image_url": image, "prompt": prompt, "duration": seconds, "resolution": "768P", "seed": seed,
                "prompt_expansion_mode": "disabled"}
    if model == "wan3":
        return {"start_image_url": image, "prompt": prompt, "duration": seconds, "resolution": "720p", "aspect_ratio": "adaptive",
                "audio": False, "seed": seed, "enable_prompt_expansion": False}
    if model == "kling3":
        return {"start_image_url": image, "prompt": prompt, "duration": str(seconds), "generate_audio": False,
                "negative_prompt": "blur, distort, low quality, morphing face, extra limbs, new characters, text"}
    return {"image_url": image, "prompt": prompt, "duration": str(seconds), "resolution": "720p", "generate_audio": False}


async def generate(model: str, frame: Path, prompt: str, dur: float, out: Path, key: str, seed: int = 0,
                   note=None, cancelled=None) -> dict:
    """Render one clip; writes `out`. Returns {"model", "seconds", "usd"}. Raises RuntimeError on failure."""
    model = model_id(model)
    m = MODELS[model]
    secs = seconds_for(model, dur)
    body = _payload(model, await asyncio.to_thread(_image_data_uri, frame), prompt[:1800], secs, int(seed) % 2147483647)
    hdr = {"Authorization": f"Key {key}"}
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.post(f"https://queue.fal.run/{m['endpoint']}", headers=hdr, json=body)
        if r.status_code >= 400:
            raise RuntimeError(f"{m['label']}: submit failed {r.status_code}: {r.text[:300]}")
        sub = r.json()
        waited = 0
        while True:
            if cancelled and cancelled():
                from job_queue import JobCancelled
                try:  # stop the paid render too, if the provider still can
                    await c.put(sub.get("cancel_url") or f"{sub['status_url'].rsplit('/status', 1)[0]}/cancel", headers=hdr)
                except Exception:
                    pass
                raise JobCancelled()
            s = (await c.get(sub["status_url"], headers=hdr)).json()
            st = str(s.get("status", "")).upper()
            if st == "COMPLETED":
                break
            if st in ("FAILED", "ERROR", "CANCELLED"):
                raise RuntimeError(f"{m['label']}: {st} {str(s)[:300]}")
            if note:
                await note(f"{m['label']} is animating the approved frame ({'queued' if st == 'IN_QUEUE' else 'rendering'}, {waited // 60} min)")
            if waited > TIMEOUT_S:
                raise RuntimeError(f"{m['label']}: no result after {TIMEOUT_S // 60} min")
            await asyncio.sleep(POLL_S)
            waited += POLL_S
        res = await c.get(sub["response_url"], headers=hdr)
        if res.status_code >= 400:
            raise RuntimeError(f"{m['label']}: {res.status_code}: {res.text[:300]}")
        url = ((res.json() or {}).get("video") or {}).get("url")
        if not url:
            raise RuntimeError(f"{m['label']}: response had no video")
        out.parent.mkdir(parents=True, exist_ok=True)
        async with c.stream("GET", url, timeout=300) as v:
            v.raise_for_status()
            with open(out, "wb") as fh:
                async for chunk in v.aiter_bytes(1 << 16):
                    fh.write(chunk)
    return {"model": model, "seconds": secs, "usd": round(secs * m["usd_per_s"], 3)}
