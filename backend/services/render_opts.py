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
    "finish": ("cinematic", "clean"),     # cinematic = one vignette + fine film grain over the whole film
    "art_style": ("", "painterly_cinematic", "anime_2d", "amar_chitra_katha", "miniature", "watercolor_storybook",
                  "pattachitra"),         # "" = the channel's style; presets tested 2026-10-20 (ops/style_test_20261020)
}
DEFAULTS = {"aspect": "9:16", "captions": "karaoke", "caption_pos": "bottom", "motion": "kenburns", "fx": "auto",
            "music": "auto", "voice": "", "language": "", "sfx": "auto", "multishot": "off", "transition": "dissolve", "finish": "cinematic", "art_style": ""}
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
    # a channel default sits between the global defaults and the story's own choice (owner 2026-10-25:
    # GD_Shrimad_Katha long videos 16:9 for YouTube; its teaser Shorts set 9:16 on the story)
    opts = {**DEFAULTS, **sanitize(channel.get("render_defaults") or {}), **sanitize(story.get("render") or {})}
    opts["voice_spec"] = opts["voice"] or channel.get("voice", "")
    opts["lang"] = opts["language"] or channel.get("language", "hi") or "hi"
    return opts


def signature(opts: dict, *keys) -> str:
    return hashlib.sha1(json.dumps([opts.get(k) for k in keys]).encode()).hexdigest()[:12]


# Changing these re-renders segment clips (frames are kept); changing VOICE_KEYS also re-synthesizes narration.
CLIP_KEYS = ("aspect", "captions", "caption_pos", "motion", "fx")
VOICE_KEYS = ("voice_spec", "lang")
VISUAL_KEYS = ("art_style",)           # a new art style needs new stills (and therefore new clips)


# 2D art-style presets (owner review 2026-10-20: "realistic & professional, keeping it 2D"). Full-bleed: decorative
# borders waste the vertical frame, clash with captions and get animated by the clip model.
ART_STYLES = {
    "painterly_cinematic": "Semi-realistic painterly 2D concept art, cinematic matte painting, dramatic volumetric light, "
                           "detailed brushwork, epic Indian mythology film keyframe",
    "anime_2d": "High-quality 2D animated film still, hand-painted backgrounds, cel-shaded characters with clean lines, "
                "soft cinematic lighting, Indian mythology animated feature",
    "amar_chitra_katha": "Amar Chitra Katha Indian comic book art, bold clean ink outlines, flat vivid colours, "
                         "dramatic expressive faces, classic Indian comic illustration",
    "miniature": "Traditional Indian miniature painting, Rajput-Pahari style, rich mineral pigments, gold accents, "
                 "delicate linework",
    "watercolor_storybook": "Watercolour storybook illustration, soft washes, gentle ink lines, warm paper texture, "
                            "children's picture-book Indian mythology",
    "pattachitra": "Odisha Pattachitra folk painting, bold black outlines, earthy red ochre and indigo palette, "
                   "stylised figures",
}
FULL_BLEED = ", full-bleed image with no decorative border or frame"


def art_style(story: dict, channel: dict) -> str:
    """The visual style text for every image/clip prompt of this story."""
    key = ((story.get("render") or {}).get("art_style") or "")
    if key in ART_STYLES:
        return ART_STYLES[key] + FULL_BLEED
    return (channel.get("style_prefix") or story.get("visual_style") or "Indian miniature painting style").strip()
