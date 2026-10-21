"""Story size limits (owner 2026-10-21: videos of 4-10 minutes). The studio stills batch takes 24 scenes per request;
longer stories are rendered in parts of PART_SCENES (services/studio_local)."""
MAX_SCENES = 60       # ~10 min at ~10 s per scene
MAX_SECONDS = 600     # 10 minutes
PART_SCENES = 24      # studio stills batch limit per request
