"""Word-timed captions ("karaoke" / "bold" styles) for narrated segments.

Timing: when the TTS provider reports word boundaries (Edge TTS) they are used as-is. Otherwise the words are laid onto the
narration's speech regions (ffmpeg silencedetect) in proportion to their length, with a little extra weight after punctuation,
so captions pause when the voice pauses. Works for any script (Hindi/Bengali included) with no model download.

Rendering: one transparent PNG per caption state (PIL + RAQM shaping, same fonts as the static captions) chained into a timed
ffconcat track that make_segment_clip / compose_ai_clip overlay as a single input. Style "classic" keeps the old static PNG.
"""
import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

STYLES = ("karaoke", "bold", "classic", "none")
POSITIONS = ("bottom", "middle", "top")
ACTIVE = (251, 191, 36, 255)
IDLE = (255, 255, 255, 255)
_PUNCT = re.compile(r"[,.!?;:।॥…—\-\"'”“]+$")


# ---------- timing ----------
def speech_regions(audio: Path, total: float, noise_db: int = -34, min_sil: float = 0.16) -> list:
    """[(start, end)] of non-silent audio. Falls back to the whole clip."""
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(audio), "-af",
                              f"silencedetect=noise={noise_db}dB:d={min_sil}", "-f", "null", "-"],
                             capture_output=True, text=True, timeout=60).stderr
    except Exception:
        return [(0.0, total)]
    sil, start = [], None
    for line in out.splitlines():
        m = re.search(r"silence_start: ([\d.]+)", line)
        if m:
            start = float(m.group(1))
        m = re.search(r"silence_end: ([\d.]+)", line)
        if m and start is not None:
            sil.append((start, float(m.group(1))))
            start = None
    if start is not None:
        sil.append((start, total))
    regions, cur = [], 0.0
    for a, b in sil:
        if a - cur > 0.05:
            regions.append((cur, a))
        cur = max(cur, b)
    if total - cur > 0.05:
        regions.append((cur, total))
    return regions or [(0.0, total)]


def estimate_timings(words: list, regions: list) -> list:
    """Map words onto the concatenated speech time by length weight. Returns [(start, end)] per word."""
    if not words:
        return []
    weights = [len(w) + 2 + (3 if _PUNCT.search(w) else 0) for w in words]
    total_w = float(sum(weights))
    speech = sum(b - a for a, b in regions) or 1e-6

    def at(x):  # x in [0, speech] -> absolute time
        for a, b in regions:
            if x <= b - a:
                return a + x
            x -= b - a
        return regions[-1][1]

    out, acc = [], 0.0
    for w in weights:
        s = acc / total_w * speech
        acc += w
        e = acc / total_w * speech
        out.append((round(at(s), 3), round(at(e), 3)))
    return out


def word_timings(text: str, audio: Path, duration: float = 0.0) -> tuple:
    """(words, [(start, end)]) for the narration audio. Uses the provider's word boundaries (<audio>.words.json) when
    present, scaled for any uniform tempo change applied after synthesis (humanize / fit-to-length)."""
    from services.media import ffprobe_duration

    words = text.split()
    audio_dur = ffprobe_duration(audio) or duration
    side = Path(str(audio) + ".words.json")
    if side.exists():
        try:
            data = json.loads(side.read_text())
            if " ".join(str(data.get("text", "")).split()) == text and len(data.get("times", [])) == len(words):
                k = audio_dur / float(data.get("src_duration") or audio_dur)
                return words, [(a * k, b * k) for a, b in data["times"]]
        except (OSError, ValueError, TypeError):
            pass
    return words, estimate_timings(words, speech_regions(audio, audio_dur))


# ---------- grouping ----------
def group_words(words: list, font, max_w: float, max_words: int) -> list:
    """Split into on-screen groups (index lists): at most max_words, never wider than max_w, break after punctuation."""
    groups, cur = [], []
    for i, w in enumerate(words):
        trial = " ".join(words[j] for j in cur + [i])
        if cur and (len(cur) >= max_words or font.getlength(trial) > max_w):
            groups.append(cur)
            cur = []
        cur.append(i)
        if _PUNCT.search(w) and len(cur) >= 2:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


# ---------- rendering ----------
def _style_params(style: str, W: int, H: int) -> dict:
    k = min(W, H) / 1080.0
    if style == "bold":
        return {"size": int(92 * k), "max_words": 2, "stroke": int(10 * k), "box": False, "upper": False}
    return {"size": int(66 * k), "max_words": 4, "stroke": int(8 * k), "box": True, "upper": False}


def _height(p) -> int:
    return int(p["size"] * 1.9) + 30  # room for tall Indic vowel signs above/below the line


def _draw_group(words, active, font, p, W) -> Image.Image:
    from services.media import script_of

    space = font.getlength(" ")
    widths = [font.getlength(w) for w in words]
    line_w = sum(widths) + space * (len(words) - 1)
    h = _height(p)
    img = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x0 = (W - line_w) / 2
    if p["box"]:
        d.rounded_rectangle([x0 - 28, 6, x0 + line_w + 28, h - 6], radius=22, fill=(0, 0, 0, 120))
    rtl = script_of(" ".join(words)) == "ara"  # Urdu reads right to left: first word at the right edge
    x = x0 + line_w if rtl else x0
    for i, (w, ww) in enumerate(zip(words, widths)):
        if rtl:
            x -= ww
        d.text((x, h / 2), w, font=font, fill=ACTIVE if i == active else IDLE, anchor="lm",
               stroke_width=p["stroke"], stroke_fill=(0, 0, 0, 255))
        x += -space if rtl else ww + space
    return img


def build_track(text: str, audio: Path, duration: float, out_dir: Path, style: str, W: int, H: int,
                offset: float = 0.0) -> Path:
    """Render the caption states and an ffconcat file timing them over `duration` seconds. Returns the .ffconcat path."""
    from services.media import font_for_text

    out_dir.mkdir(parents=True, exist_ok=True)
    words, times = word_timings(text, audio, max(0.1, duration - offset))
    if not words:
        return None
    p = _style_params(style, W, H)
    font = font_for_text(text, p["size"])
    blank = out_dir / "blank.png"
    Image.new("RGBA", (W, _height(p)), (0, 0, 0, 0)).save(blank)  # every state has one size: no mid-stream graph reinit
    entries, t = [], 0.0  # (png, seconds)
    k = 0
    for grp in group_words(words, font, W * 0.86, p["max_words"]):
        g_words = [words[i] for i in grp]
        for pos, i in enumerate(grp):
            s, e = times[i]
            s += offset
            e = times[grp[pos + 1]][0] + offset if pos + 1 < len(grp) else e + offset
            if s > t + 0.02:
                entries.append((blank, s - t))
                t = s
            png = out_dir / f"c{k:03d}.png"
            _draw_group(g_words, pos, font, p, W).save(png)
            k += 1
            entries.append((png, max(0.04, e - t)))
            t = max(t, e)
    if duration > t:
        entries.append((blank, duration - t))
    lines = ["ffconcat version 1.0"]
    for png, sec in entries:
        lines += [f"file '{png.resolve()}'", f"duration {sec:.3f}"]
    lines.append(f"file '{entries[-1][0].resolve()}'")  # concat demuxer ignores the last duration otherwise
    track = out_dir / "track.ffconcat"
    track.write_text("\n".join(lines) + "\n")
    return track


def overlay_y(position: str, H: int) -> str:
    """ffmpeg overlay y expression for a caption of height h on a canvas of height H."""
    if position == "top":
        return f"{int(H * 0.09)}"
    if position == "middle":
        return f"(H-h)/2+{int(H * 0.12)}"
    return f"H-h-{int(H * (0.13 if H > 1500 else 0.08))}"


def caption_input(path) -> list:
    """ffmpeg input args for a caption produced by build() (static PNG or timed track)."""
    path = Path(path)
    if path.suffix == ".ffconcat":
        return ["-f", "concat", "-safe", "0", "-i", str(path)]
    return ["-i", str(path)]


def build(text: str, audio: Path, duration: float, base: Path, style: str, W: int, H: int, offset: float = 0.0):
    """Caption for one segment: None (style none / no text), a static PNG (classic) or a timed .ffconcat track."""
    from services.media import render_caption

    text = " ".join(str(text or "").split())
    if not text or style == "none":
        return None
    if style == "classic" or not audio or not Path(audio).exists():
        png = base.with_suffix(".png")
        render_caption(text, png, width=W, size=int(52 * min(W, H) / 1080))
        return png
    return build_track(text, Path(audio), duration, base, style, W, H, offset=offset)
