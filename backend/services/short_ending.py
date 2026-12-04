"""Locate the channel's spoken tagline and final subscribe card in a finished master."""
import subprocess


CARD_SECONDS = 3.2


def _thumbnail(path, at):
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-threads", "1", "-ss", str(at), "-i", str(path),
           "-frames:v", "1", "-vf", "scale=128:72,format=gray", "-threads", "1", "-f", "rawvideo", "-"]
    result = subprocess.run(cmd, capture_output=True, timeout=30, check=True)
    # Exclude the watermark in the top-right corner. Compare the lettering and button.
    raw = result.stdout
    return raw[128 * 12:128 * 62] if len(raw) == 128 * 72 else b""


def _matches(actual, expected):
    # Flat dark backgrounds must not be enough for a match.
    if not actual or len(actual) != len(expected):
        return False
    bright = [i for i, value in enumerate(expected) if value > 65]
    return len(bright) >= 20 and sum(abs(actual[i] - expected[i]) for i in bright) / len(bright) < 14


def closing_edit(source, seconds, media):
    """Return the verified non-story interval. Never infer the last story scene from its index."""
    from services.full_story_short import probe
    cache = source.parent.parent / "tmp"
    cards = sorted(cache.glob(f"{source.stem}-end-*.png"))
    tags = sorted(cache.glob(f"{source.stem}-tagline-*.mp4"))
    if seconds <= CARD_SECONDS:
        return None
    if not cards:
        # Older masters may have lost their private cache. Equal key suffixes are the same channel art.
        by_key = {p.name.rsplit("-", 1)[-1]: p for p in cache.glob("*-end-*.png")}
        cards = list(by_key.values())
    if not cards:
        return None
    card = _thumbnail(source, seconds - CARD_SECONDS / 2)
    if not any(_matches(card, _thumbnail(path, 0)) for path in cards):
        return None
    card_start = seconds - CARD_SECONDS
    for path in tags:
        length = probe(path)[0]
        start = card_start - length
        recorded = media.get("outro_sec")
        if recorded and abs(recorded - CARD_SECONDS - length) > .15:
            continue
        if start <= 0 or length < 1:
            continue
        ref = _thumbnail(path, length / 2)
        if _matches(_thumbnail(source, max(0, start - .3)), ref):
            continue
        if all(_matches(_thumbnail(source, start + length * frac), ref) for frac in (0.25, 0.75)):
            # Give the preceding scene a frame of tolerance for AAC padding / frame rounding.
            return {"start": start + .04, "end": card_start, "card_seconds": CARD_SECONDS}
    # The assembly manifest also identifies the boundary after cached audio/video clips are cleaned up.
    recorded = media.get("outro_sec") or 0
    if media.get("tagline") and CARD_SECONDS + 1 < recorded < seconds:
        length = recorded - CARD_SECONDS
        start = seconds - recorded
        ref = _thumbnail(source, start + length * .5)
        if (not _matches(card, ref) and not _matches(_thumbnail(source, max(0, start - .3)), ref)
                and all(_matches(_thumbnail(source, start + length * f), ref) for f in (.2, .8))):
            return {"start": start + .08, "end": card_start, "card_seconds": CARD_SECONDS}
    # Already ends with only the subscribe card. Replace its fade with a silent held image.
    if not media.get("tagline") and (media.get("outro_sec") or CARD_SECONDS) <= CARD_SECONDS + .12:
        return {"start": card_start, "end": card_start, "card_seconds": CARD_SECONDS}
    return None
