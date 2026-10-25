"""Attribution-free renders (owner 2026-10-25: no credit block in GD_Shrimad_Katha descriptions). A channel with
"attribution_free": true only uses material whose licence needs no credit — public-domain / CC0 sound effects and
music tracks recorded as CC0, public domain or Pixabay licence; with nothing suitable the generated score is used.
Credits then stay empty because nothing credited is in the video (removing required credits instead would breach
the CC BY licences)."""
from contextvars import ContextVar

_FREE_ONLY: ContextVar = ContextVar("attribution_free", default=False)
FREE = ("cc0", "public domain", "pixabay", "freepd", "no attribution")


def set_for(channel: dict):
    return _FREE_ONLY.set(bool((channel or {}).get("attribution_free")))


def free_only() -> bool:
    return _FREE_ONLY.get()


def needs_no_credit(license_text: str) -> bool:
    low = str(license_text or "").lower()
    return any(k in low for k in FREE) and "cc by" not in low
