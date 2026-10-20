"""Usage-credit pricing and recharge bonus computation (ported from NyAI).

One usage credit costs ``TOKEN_PRICE_INR`` (INR 1 by default). The quoted
amount is the final amount charged; no tax is calculated or displayed.
"""
import math

from billing_common import SETTINGS


def bonus_fraction(amount_inr: float) -> float:
    for min_amt, frac in sorted(SETTINGS.BONUS_TIERS, reverse=True):
        if amount_inr >= min_amt:
            return frac
    return 0.0


def quote(amount_inr: float) -> dict:
    """Return the credit breakdown for a recharge of ``amount_inr``."""
    amount_inr = round(float(amount_inr), 2)
    base_tokens = int(math.floor(amount_inr / SETTINGS.TOKEN_PRICE_INR))
    frac = bonus_fraction(amount_inr)
    bonus_tokens = int(math.floor(base_tokens * frac))
    return {
        "amount_inr": amount_inr,
        "token_price_inr": SETTINGS.TOKEN_PRICE_INR,
        "base_tokens": base_tokens,
        "bonus_fraction": frac,
        "bonus_tokens": bonus_tokens,
        "total_tokens": base_tokens + bonus_tokens,
    }


def tiers() -> list:
    return [{"min_inr": m, "bonus_pct": round(f * 100)} for m, f in sorted(SETTINGS.BONUS_TIERS)]


# ---------------- Video quotes ---------------------------------------------
def cloud_scene_seconds(story: dict) -> int:
    """Expected seconds per scene (the clip is generated at the scene's length)."""
    n = max(1, len(((story.get("script") or {}).get("chunks") or [])))
    return int(max(5, min(12, round((max(30, int(story.get("target_seconds") or 90)) - 3.2) / n + 0.6))))


def cloud_clip_cost(story: dict, cloud_key_source: str) -> int:
    from services import cloud_video
    if cloud_key_source == "user":
        return SETTINGS.CLOUD_OWN_KEY_PER_SCENE
    m = cloud_video.model_id(story.get("clip_cloud_model") or "")
    return SETTINGS.CLOUD_TOKENS_PER_SEC[m] * cloud_video.seconds_for(m, cloud_scene_seconds(story))


def video_quote(story: dict, key_source: str, pending_clips: int = 0, clip_engine: str = "studio",
                clip_res: str = "480", cloud_key_source: str = "", pending_idx: list = None) -> dict:
    """Token price of one render, itemised. per_clip is refunded for every planned clip that falls back to a still."""
    from services import render_opts

    opts = render_opts.resolve(story)
    mode = story.get("mode") or "slide"
    S = SETTINGS
    lines = []
    if story.get("source_story_id"):
        lines.append(("Language version (visuals reused)", S.VIDEO_COST_LANGUAGE))
    elif mode == "stock":
        lines.append(("Stock-footage video", S.VIDEO_COST_STOCK))
    else:
        base = S.VIDEO_COST_USER_KEY if key_source == "user" else S.VIDEO_COST_PLATFORM_KEY
        lines.append(("Video" + (" (own API key)" if key_source == "user" else ""), base))
    from services import motion
    if opts["motion"] == "parallax" and mode != "stock" and motion.available()[0]:
        lines.append(("Parallax living stills", S.PARALLAX_EXTRA))
    if opts["voice"].startswith("clone:"):
        lines.append(("Cloned voice", S.CLONE_VOICE_EXTRA))
    per_clip = 0
    if pending_clips:
        if clip_engine == "cloud":
            from services import cloud_video
            per_clip = cloud_clip_cost(story, cloud_key_source)
            label = cloud_video.MODELS[cloud_video.model_id(story.get("clip_cloud_model") or "")]["label"]
            label += " (own fal key)" if cloud_key_source == "user" else f" ~{cloud_video.seconds_for(story.get('clip_cloud_model') or '', cloud_scene_seconds(story))}s"
        else:
            per_clip = S.CLIP_COST_VEO if clip_engine == "gemini_veo" else (
                S.CLIP_COST_STUDIO_720 if clip_res == "720" else S.CLIP_COST_STUDIO)
            label = "AI clip scene(s)"
        lines.append((f"{pending_clips} {label} × {per_clip}", pending_clips * per_clip))
        chunks = (story.get("script") or {}).get("chunks") or []
        idx = pending_idx if pending_idx is not None else []
        driven = sum(1 for i in idx if i < len(chunks) and chunks[i].get("motion_ref") and clip_engine == "studio")
        talking = sum(1 for i in idx if i < len(chunks) and chunks[i].get("lipsync"))
        if driven:
            lines.append((f"{driven} motion-transfer scene(s) × {S.MOTION_TRANSFER_EXTRA}", driven * S.MOTION_TRANSFER_EXTRA))
        if talking:
            lines.append((f"{talking} lip-sync scene(s) × {S.LIPSYNC_EXTRA}", talking * S.LIPSYNC_EXTRA))
    return {"total": sum(a for _, a in lines), "lines": [{"label": l, "amount": a} for l, a in lines],
            "per_clip": per_clip, "clips": pending_clips, "key_source": key_source,
            "extras": {"motion_transfer": S.MOTION_TRANSFER_EXTRA, "lipsync": S.LIPSYNC_EXTRA}}


def price_list() -> dict:
    S = SETTINGS
    return {"slide_platform": S.VIDEO_COST_PLATFORM_KEY, "slide_own_key": S.VIDEO_COST_USER_KEY,
            "stock": S.VIDEO_COST_STOCK, "language_version": S.VIDEO_COST_LANGUAGE,
            "parallax_extra": S.PARALLAX_EXTRA, "clone_voice_extra": S.CLONE_VOICE_EXTRA,
            "clip_studio": S.CLIP_COST_STUDIO, "clip_studio_720": S.CLIP_COST_STUDIO_720, "clip_veo": S.CLIP_COST_VEO,
            "cloud_tokens_per_sec": dict(S.CLOUD_TOKENS_PER_SEC), "cloud_own_key_per_scene": S.CLOUD_OWN_KEY_PER_SCENE}
