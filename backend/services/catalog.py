"""The one list of production modes and clip settings. Routes, pipeline and /render/options all read these, so a
value accepted in one place is accepted everywhere. Display names live in the frontend (frontend/src/lib/ui.js MODES)."""

MODES = ("slide", "clip", "storyboard", "stock")      # selectable for scripted stories
ALL_MODES = MODES + ("stitch",)                       # stitch = the user's own uploaded media (created by /stitch)
CLIP_COVERAGES = ("mix", "full")
CLIP_ENGINES = ("studio", "gemini_veo", "cloud")


def mode(value: str, default: str = "slide") -> str:
    return value if value in MODES else default
