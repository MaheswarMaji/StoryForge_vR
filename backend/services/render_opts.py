"""Per-story render settings (story.render), with defaults from the owner's saved preset and then the channel.

Channels are shared by every account, so per-user choices (caption style, aspect ratio, music, voice, language…) live on the
story instead. Every key is optional; resolve() fills the gaps.
"""
import hashlib
import json

CHOICES = {
    "aspect": ("9:16", "16:9", "1:1"),
    "captions": ("karaoke", "bold", "classic", "none"),
    "caption_pos": ("bottom", "middle", "top"),
    "motion": ("kenburns", "parallax"),   # how stills move (slide / storyboard / clip-mix scenes that are not animated)
    "fx": ("auto", "none"),               # depth-aware particles & light with parallax motion
    "music": None,                        # "auto" | "synth" | "none" | "lib:<mood>/<file>"
    "voice": None,                        # "" = channel voice, else a voice spec (kokoro:…, edge:…, clone:…)
    "language": ("", "hi", "en", "bn", "ta", "te", "mr", "gu", "kn", "ml", "pa", "ur"),
    "sfx": ("auto", "off"),               # scene sound effects (services/sfx)
    "multishot": ("off", "key", "all"),   # Smart Shot: split long scenes into framed shots (services/multishot)
    "transition": ("dissolve", "cut"),    # between scenes: 0.25 s dissolve + audio crossfade, or hard cut
}
DEFAULTS = {"aspect": "9:16", "captions": "karaoke", "caption_pos": "bottom", "motion": "kenburns", "fx": "auto",
            "music": "auto", "voice": "", "language": "", "sfx": "auto", "multishot": "off", "transition": "dissolve"}
LANG_NAMES = {"hi": "Hindi", "en": "English", "bn": "Bengali", "ta": "Tamil", "te": "Telugu", "mr": "Marathi",
              "gu": "Gujarati", "kn": "Kannada", "ml": "Malayalam", "pa": "Punjabi", "ur": "Urdu"}


def sanitize(patch: dict) -> dict:
    """Keep only known keys with valid values."""
    out = {}
    for k, v in (patch or {}).items():
        if k not in CHOICES or v is None:
            continue
        v = str(v).strip()
        allowed = CHOICES[k]
        if allowed is not None and v not in allowed:
            continue
        if k == "music" and not (v in ("auto", "synth", "none") or (v.startswith("lib:") and ".." not in v and len(v) < 200)):
            continue
        if k == "voice" and len(v) > 120:
            continue
        out[k] = v
    return out


def resolve(story: dict, channel: dict = None) -> dict:
    """Effective settings: story.render over DEFAULTS, with voice/language falling back to the channel."""
    channel = channel or {}
    opts = {**DEFAULTS, **sanitize(story.get("render") or {})}
    opts["voice_spec"] = opts["voice"] or channel.get("voice", "")
    opts["lang"] = opts["language"] or channel.get("language", "hi") or "hi"
    return opts


def signature(opts: dict, *keys) -> str:
    return hashlib.sha1(json.dumps([opts.get(k) for k in keys]).encode()).hexdigest()[:12]


# Changing these re-renders segment clips (frames are kept); changing VOICE_KEYS also re-synthesizes narration.
CLIP_KEYS = ("aspect", "captions", "caption_pos", "motion", "fx")
VOICE_KEYS = ("voice_spec", "lang")
