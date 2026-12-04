"""Story size limits (owner 2026-10-21: videos of 4-10 minutes). The studio stills batch takes 24 scenes per request;
longer stories are rendered in parts of PART_SCENES (services/studio_local)."""
MAX_SCENES = 72       # ~10 min at ~8.3 s per scene (narration at 1.2x, owner 2026-12-04; was 60 at 1.0x)
MAX_SECONDS = 600     # 10 minutes
PART_SCENES = 24      # studio stills batch limit per request

HISTORY_MAX_SCENES = 100  # Rendered media uses two-digit indexes, from 00 through 99.
HISTORY_MAX_SECONDS = 840


def story_limits(story: dict) -> tuple[int, int]:
    if (story.get("script") or {}).get("history"):
        return HISTORY_MAX_SCENES, HISTORY_MAX_SECONDS
    return MAX_SCENES, MAX_SECONDS


def render_chunks(story: dict) -> list:
    script = story.get("script") or {}
    chunks = script.get("chunks") or []
    max_scenes, _ = story_limits(story)
    if script.get("history") and len(chunks) > max_scenes:
        raise ValueError(f"History episode has {len(chunks)} scenes. The render limit is {max_scenes}.")
    return chunks[:max_scenes]
