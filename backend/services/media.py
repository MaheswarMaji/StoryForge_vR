import asyncio
import base64
import contextvars
import math
import os
import subprocess
import re
import uuid
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, features

from services import gemini
from services.ocr import MEDIA_ROOT

SR = 44100

# Loudness targets for speech-led short-form video. -16 LUFS integrated and
# -1.5 dBTP true peak is the streaming-target envelope that keeps dialogue
# dominant without clipping on phone speakers or platform transcode.
_LOUDNORM_TARGET_I  = float(os.environ.get("LOUDNORM_I",  "-16"))
_LOUDNORM_TARGET_TP = float(os.environ.get("LOUDNORM_TP", "-1.5"))
# Broadcast narration chain (owner review 2026-10-20: "make it professional"): low-cut, de-ess, gentle compression,
# warmth + presence. Applied to every scene's narration before the mix; VOICE_POLISH=0 disables it.
VOICE_POLISH = ("highpass=f=70,deesser=i=0.4,acompressor=threshold=0.125:ratio=3:attack=5:release=150:makeup=1.6,"
                "equalizer=f=3200:t=q:w=1.2:g=2.5,equalizer=f=180:t=q:w=1:g=1.5,")
if os.environ.get("VOICE_POLISH", "1") == "0":
    VOICE_POLISH = ""
# One finish over the whole film so separately generated scenes read as one piece (render option finish=cinematic).
FINISH_GRADE = "vignette=angle=PI/6,noise=alls=4:allf=t"

_LOUDNORM_FILTER = (
    f"loudnorm=I={_LOUDNORM_TARGET_I}:TP={_LOUDNORM_TARGET_TP}:LRA=11:"
    "print_format=summary"
)
FPS = 30
W, H = 1080, 1920
TTS_PRICE_PER_CHAR = 15e-6  # tts-1 $15 / 1M chars
IMAGE_PRICE = 0.03

# Output canvas per render. produce/regenerate set it once (set_canvas) and every helper reads canvas(); the value is
# a ContextVar so concurrent renders of different aspect ratios never see each other's size.
ASPECTS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}
_CANVAS = contextvars.ContextVar("canvas", default=(W, H))


def canvas() -> tuple:
    return _CANVAS.get()


def set_canvas(aspect: str):
    _CANVAS.set(ASPECTS.get(aspect, ASPECTS["9:16"]))


def _media_size(path: Path) -> tuple:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=width,height", "-of", "csv=p=0:s=x", str(path)],
                             capture_output=True, text=True, timeout=30)
        w, h = out.stdout.strip().split("\n")[0].split("x")[:2]
        return int(w), int(h)
    except Exception:
        return 0, 0


def _mismatched(sw: int, sh: int, cw: int, ch: int) -> bool:
    """True when cropping the source to the canvas would cut away more than ~25% of it."""
    if not sw or not sh:
        return False
    r = (sw / sh) / (cw / ch)
    return r < 0.75 or r > 1.33


def _fit_chain(src: str, out: str, sw: int = 0, sh: int = 0) -> str:
    """Filter chain scaling input [src] to the canvas as [out]: crop to fill, or (very different shape) the whole picture
    over a blurred, darkened copy of itself."""
    cw, ch = canvas()
    if not _mismatched(sw, sh, cw, ch):
        return f"[{src}]scale={cw}:{ch}:force_original_aspect_ratio=increase,crop={cw}:{ch},setsar=1[{out}]"
    return (f"[{src}]split[{out}_a][{out}_b];"
            f"[{out}_a]scale={cw}:{ch}:force_original_aspect_ratio=increase,crop={cw}:{ch},boxblur=28:3,eq=brightness=-0.09[{out}_bg];"
            f"[{out}_b]scale={cw}:{ch}:force_original_aspect_ratio=decrease[{out}_fg];"
            f"[{out}_bg][{out}_fg]overlay=(W-w)/2:(H-h)/2,setsar=1[{out}]")


def plate_for(frame: Path) -> Path:
    """A still sized for the canvas: the frame itself when its shape is close enough (ffmpeg crops), else a
    canvas-sized copy with a blurred fill (portrait AI frames in a 16:9 / 1:1 video)."""
    from PIL import ImageFilter, ImageEnhance

    cw, ch = canvas()
    try:
        with Image.open(frame) as im:
            sw, sh = im.size
            if not _mismatched(sw, sh, cw, ch):
                return frame
            out = Path(frame).with_name(f"{Path(frame).stem}.plate{cw}x{ch}.png")
            if out.exists() and out.stat().st_mtime >= Path(frame).stat().st_mtime:
                return out
            src = im.convert("RGB")
    except OSError:
        return frame
    k = max(cw / sw, ch / sh)
    bg = src.resize((int(sw * k) + 1, int(sh * k) + 1)).crop((0, 0, cw, ch)).filter(ImageFilter.GaussianBlur(40))
    bg = ImageEnhance.Brightness(bg).enhance(0.8)
    k = min(cw / sw, ch / sh)
    fg = src.resize((int(sw * k), int(sh * k)), Image.LANCZOS)
    bg.paste(fg, ((cw - fg.width) // 2, (ch - fg.height) // 2))
    bg.save(out)
    return out


def _caption_overlay(fc: str, inputs: list, idx: int, caption, caption_pos: str):
    """Append a caption (static PNG or timed track from services.captions) to the filter graph. Returns (fc, idx)."""
    from services import captions as _cap

    cw, ch = canvas()
    if caption and Path(caption).exists():
        inputs += _cap.caption_input(caption)
        if Path(caption).suffix == ".ffconcat":
            fc += f";[{idx}:v]format=rgba[cap];[bg][cap]overlay=0:{_cap.overlay_y(caption_pos, ch)}:eof_action=pass[v]"
        else:
            fc += f";[{idx}:v]scale={int(cw * 0.89)}:-1[cap];[bg][cap]overlay=(W-w)/2:{_cap.overlay_y(caption_pos, ch)}[v]"
        return fc, idx + 1
    return fc + ";[bg]null[v]", idx

_FONT_CANDIDATES = {
    "dev": ["/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansDevanagariUI-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
            "/usr/share/fonts/noto/NotoSansDevanagari-Bold.ttf",
            "/usr/local/share/fonts/NotoSansDevanagari-Bold.ttf"],
    "ben": ["/usr/share/fonts/truetype/noto/NotoSansBengali-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansBengaliUI-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf",
            "/usr/share/fonts/noto/NotoSansBengali-Bold.ttf"],
    "lat": ["/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
}

# Complex scripts (Devanagari/Bengali) need HarfBuzz shaping — force RAQM when Pillow
# was built with it; the BASIC engine renders matras/conjuncts as broken glyphs ("boxes").
_RAQM = features.check("raqm")
_LAYOUT = ImageFont.Layout.RAQM if _RAQM else ImageFont.Layout.BASIC
_FC_LANG = {"dev": "hi", "ben": "bn", "lat": "en"}
_FC_CACHE: dict = {}


def _fc_match(lang: str) -> str:
    """Locate a font for a language via fontconfig — portable across distros/paths."""
    if lang in _FC_CACHE:
        return _FC_CACHE[lang]
    path = ""
    try:
        out = subprocess.run(["fc-match", "-f", "%{file}", f":lang={lang}"],
                             capture_output=True, text=True, timeout=5)
        cand = out.stdout.strip()
        if cand and Path(cand).exists():
            path = cand
    except Exception:
        path = ""
    _FC_CACHE[lang] = path
    return path


def _img_tts_keys():
    from services.llm import candidate_keys
    return candidate_keys()


# Unicode blocks of the scripts captions can contain -> fontconfig language used to find a font for them.
_SCRIPTS = (("dev", 0x0900, 0x097F), ("ben", 0x0980, 0x09FF), ("pan", 0x0A00, 0x0A7F), ("guj", 0x0A80, 0x0AFF),
            ("tam", 0x0B80, 0x0BFF), ("tel", 0x0C00, 0x0C7F), ("kan", 0x0C80, 0x0CFF), ("mal", 0x0D00, 0x0D7F),
            ("ara", 0x0600, 0x06FF))
_FC_LANG.update({"pan": "pa", "guj": "gu", "tam": "ta", "tel": "te", "kan": "kn", "mal": "ml", "ara": "ur"})


def script_of(text: str) -> str:
    """Majority script of the text. The danda (U+0964/65) is shared by Bengali, Gurmukhi etc., so it is not counted."""
    counts = {}
    for c in text:
        o = ord(c)
        if o in (0x0964, 0x0965):
            continue
        for name, lo, hi in _SCRIPTS:
            if lo <= o <= hi:
                counts[name] = counts.get(name, 0) + 1
                break
    return max(counts, key=counts.get) if counts else "lat"


def font_for_text(text: str, size: int) -> ImageFont.FreeTypeFont:
    kind = script_of(text)
    for p in _FONT_CANDIDATES.get(kind, ()):
        if Path(p).exists():
            return ImageFont.truetype(p, size, layout_engine=_LAYOUT)
    # Portable fallback: ask fontconfig for a font that covers this language.
    fc = _fc_match(_FC_LANG[kind])
    if fc:
        return ImageFont.truetype(fc, size, layout_engine=_LAYOUT)
    if kind != "lat":
        # Indic text with load_default() renders as boxes — surface the missing dependency.
        print(f"[media] WARNING: no {kind} font found (raqm={_RAQM}); "
              "install fonts-noto + a raqm-enabled Pillow to render Indic captions.",
              flush=True)
        for p in _FONT_CANDIDATES["lat"]:
            if Path(p).exists():
                return ImageFont.truetype(p, size, layout_engine=_LAYOUT)
    return ImageFont.load_default()


def tts_cost(text: str) -> float:
    return len(text) * TTS_PRICE_PER_CHAR


GEMINI_TO_OPENAI_VOICE = {
    "charon": "onyx", "kore": "coral", "puck": "nova", "leda": "fable",
    "aoede": "shimmer", "fenrir": "ash", "zephyr": "sage", "orbit": "echo",
}
OPENAI_VOICES = {"alloy", "ash", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer"}


async def synthesize_voice(text: str, voice: str, speed: float, out_path: Path,
                           lang_hint: str = None, direction: str = None,
                           expressive: bool = False) -> float:
    """Local-first TTS; Gemini is permitted only by an explicit gemini: voice."""
    from services import router

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not lang_hint:
        v = (voice or "").lower()
        lang_hint = {"charon": "hi", "kore": "bn", "leda": "bn", "aoede": "hi"}.get(
            v.split(":", 1)[-1], "hi" if v.startswith("gemini:") else "en")
    clean = " ".join(str(text).split())[:3500]
    res = await router.tts(clean, voice or "", lang_hint, out_path,
                           direction=direction, expressive=expressive, speed=speed)
    return res["duration"]


async def openai_tts(text: str, voice_spec: str, out_path: Path) -> float:
    from openai import AsyncOpenAI
    clean = " ".join(str(text).split())[:3500]
    last_err = None
    for key in _img_tts_keys():
        try:
            vo = voice_spec
            if vo.startswith("gemini:"):
                vo = GEMINI_TO_OPENAI_VOICE.get(vo.split(":", 1)[1].lower(), "onyx")
            if vo not in OPENAI_VOICES:
                vo = "onyx"
            client = AsyncOpenAI(api_key=key, timeout=120)
            audio = await client.audio.speech.create(
                model="tts-1", voice=vo, input=clean,
                speed=max(0.25, min(4.0, 1.0)), response_format="mp3")
            out_path.write_bytes(audio.content)
            return ffprobe_duration(out_path)
        except Exception as e:
            last_err = e
            if "budget" in str(e).lower() or "credit" in str(e).lower() or "429" in str(e):
                continue
    raise RuntimeError(f"TTS failed after retries: {str(last_err)[:200]}")


GTTS_TIMEOUT = float(os.environ.get("GTTS_TIMEOUT_SECONDS", "20"))
GTTS_LANGS = {"hi", "bn", "en", "ta", "te", "mr", "gu", "kn", "ml", "ur", "pa"}


async def gtts_tts(text: str, lang: str, out_path: Path) -> float:
    """Last resort in the local TTS chain — the ONLY one of the three that makes a
    real network call (translate.google.com). Every other network call in this
    codebase already has an explicit timeout (httpx/OpenAI clients); this one
    didn't, so on a box with no outbound internet (e.g. the local trial rig) it
    hangs forever with no exception — which then permanently occupies a
    SEGMENT_CONCURRENCY slot and stalls the whole render. Bound it two ways:
    gTTS's own `timeout=` (if this version supports it) so the request itself
    gives up, AND an outer wait_for as a backstop that turns "hung forever"
    into a normal provider failure so the router can move on / surface the
    error instead of the pipeline looking stuck.
    """
    from gtts import gTTS

    def _gen():
        kwargs = dict(text=text[:2900], lang=lang if lang in GTTS_LANGS else "en",
                     slow=False)
        try:
            gTTS(timeout=GTTS_TIMEOUT, **kwargs).save(str(out_path))
        except TypeError:
            # Older gTTS without a `timeout` kwarg — the outer wait_for below
            # still bounds our wait, even though the leaked thread/socket
            # keeps trying in the background.
            gTTS(**kwargs).save(str(out_path))

    await asyncio.wait_for(asyncio.to_thread(_gen), timeout=GTTS_TIMEOUT + 10)
    return ffprobe_duration(out_path)


async def compose_ai_clip(ai_video: Path, narration: Path, caption: Path, out: Path, dur: float,
                          hook_card: Path = None, voice_volume: float = 1.0, fit: str = "loop",
                          caption_pos: str = "bottom", silence_pad: float = 0.0):
    """Fit a video (AI, stock or user-uploaded) to the narration length, burn captions and mix voice.

    fit="loop" repeats the clip (user footage). fit="hold" is for generated scene clips: a visible
    loop restart breaks the illusion, so the clip is slowed slightly (max 1.25x) and its last frame
    is held for any remaining narration."""
    out.parent.mkdir(parents=True, exist_ok=True)
    cw, ch = canvas()
    fade_out = max(0.0, dur - 0.35)
    timing = ""
    if fit == "sync":  # lip-synced video: already on the narration's timeline — never re-time it, only hold the end
        rest = dur - (ffprobe_duration(ai_video) or dur)
        timing = f"fps={FPS},tpad=stop_mode=clone:stop_duration={rest + 0.5:.2f}," if rest > 0 else ""
    elif fit == "hold":
        src = ffprobe_duration(ai_video) or dur
        slow = min(1.25, max(1.0, dur / src))
        rest = dur - src * slow
        # fps BEFORE tpad: after setpts alone, tpad adds no frames (ffmpeg 7) and every scene's video ended ~6 s in
        # while the narration ran on — the "freeze" in the Dhundhumar review (2026-10-20)
        timing = f"setpts={slow:.3f}*PTS," + (f"fps={FPS},tpad=stop_mode=clone:stop_duration={rest + 0.5:.2f}," if rest > 0 else "")
    sw, sh = _media_size(ai_video)
    fc = (
        f"[0:v]{timing}null[src];{_fit_chain('src', 'fit', sw, sh)};"
        f"[fit]fps={FPS},eq=saturation=1.1:contrast=1.04,"
        f"fade=t=in:st=0:d=0.25,fade=t=out:st={fade_out:.2f}:d=0.32[bg]"
    )
    inputs = (["-i", str(ai_video)] if fit in ("hold", "sync") else ["-stream_loop", "-1", "-i", str(ai_video)]) + ["-i", str(narration)]
    fc, idx = _caption_overlay(fc, inputs, 2, caption, caption_pos)
    vmap = "[v]"
    if hook_card and Path(hook_card).exists():
        fc += f";[{idx}:v]scale={cw}:-1[hook];[v][hook]overlay=(W-w)/2:{int(ch * 0.078)}:enable='lte(t,2.6)'[v2]"
        vmap = "[v2]"
        inputs += ["-i", str(hook_card)]
    pad = f"adelay={int(silence_pad * 1000)}|{int(silence_pad * 1000)}," if silence_pad > 0 else ""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-y", *inputs,
        "-filter_complex", fc, "-map", vmap, "-map", "1:a", "-af",
        f"{VOICE_POLISH}{pad}apad,volume={max(0.25, min(3.0, float(voice_volume or 1.0))):.3f}",
        "-t", f"{dur:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        str(out) + ".tmp.mp4", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg ai-clip failed: {err.decode()[-600:]}")
    os.replace(str(out) + ".tmp.mp4", str(out))


async def fit_audio_to_budget(src: Path, budget: float, max_tempo: float = 1.35) -> float:
    """Gently speed up narration (in place) so a segment fits its time budget.

    Only speeds UP (never slows), capped at max_tempo so the voice stays natural.
    Returns the resulting duration. Keeps total video length close to the target
    instead of overrunning (the 60s→78s drift).
    """
    cur = ffprobe_duration(src)
    if budget <= 0 or cur <= budget + 0.35:
        return cur
    tempo = min(max_tempo, cur / budget)
    if tempo <= 1.01:
        return cur
    tmp = Path(f"{src}.fit{src.suffix or '.mp3'}")
    codec = ["-c:a", "libmp3lame", "-q:a", "2"] if src.suffix == ".mp3" else ["-c:a", "pcm_s16le"]
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", str(src), "-af", f"atempo={tempo:.3f}",
            "-ar", "44100", "-ac", "2", *codec, str(tmp),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        _, err = await proc.communicate()
        if proc.returncode != 0:
            print(f"[media] fit_audio skipped: {err.decode()[-140:]}", flush=True)
            tmp.unlink(missing_ok=True)
            return cur
        os.replace(tmp, src)
        return ffprobe_duration(src)
    except Exception:
        tmp.unlink(missing_ok=True)
        return cur


def ffprobe_duration(path: Path) -> float:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, check=True,
        )
        return float(out.stdout.strip())
    except Exception:
        return 10.0


async def generate_image(prompt: str, out_path: Path, ref_image: Path = None, session: str = "img",
                         require_reference: bool = False):
    """Delegates to the provider chain in imagegen. Returns True if an AI image was generated."""
    from services.imagegen import generate_image as _gen
    return await _gen(prompt, out_path, ref_image=ref_image, session=session,
                      require_reference=require_reference)


def render_caption(text: str, out_png: Path, width: int = 1080, size: int = 52):
    font = font_for_text(text, size)
    max_w = width - 140
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if font.getlength(trial) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    lines = lines[:6]

    lh = int(size * 1.4)
    h = lh * len(lines) + 56
    img = Image.new("RGBA", (width, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([24, 8, width - 24, h - 8], radius=20, fill=(0, 0, 0, 110))
    y = 28
    for ln in lines:
        d.text((width // 2, y), ln, font=font, fill=(255, 255, 255, 255),
               anchor="ma", stroke_width=7, stroke_fill=(0, 0, 0, 255))
        y += lh
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)
    return out_png


MOODS = {
    "devotional": {"root": 196.0, "scale": [0, 2, 3, 5, 7, 10], "bpm": 66, "drums": "soft", "drone": True},
    "suspense": {"root": 110.0, "scale": [0, 1, 3, 5, 6], "bpm": 74, "drums": "pulse", "drone": True},
    "horror": {"root": 65.4, "scale": [0, 1, 4, 6], "bpm": 80, "drums": "creak", "drone": True},
    "moral": {"root": 261.6, "scale": [0, 2, 4, 5, 7, 9], "bpm": 78, "drums": "soft", "drone": True},
    "action": {"root": 146.8, "scale": [0, 2, 3, 5, 7, 8], "bpm": 132, "drums": "dhol", "drone": False},
    "sad": {"root": 220.0, "scale": [0, 2, 3, 5, 7, 8], "bpm": 56, "drums": None, "drone": True},
    "happy": {"root": 293.7, "scale": [0, 2, 4, 7, 9], "bpm": 112, "drums": "soft", "drone": False},
}


def _tone(freq, dur, vol=0.5, harmonics=(1.0, 0.35, 0.12), decay=None, attack=0.01):
    t = np.arange(int(SR * dur)) / SR
    w = np.zeros_like(t)
    for i, amp in enumerate(harmonics):
        w += amp * np.sin(2 * np.pi * freq * (i + 1) * t + 0.1 * i)
    env = np.minimum(1.0, t / max(attack, 1e-3))
    if decay:
        env = env * np.exp(-t / decay)
    return w * env * vol


def _noise_burst(dur, vol=0.3, decay=0.06):
    rng = np.random.default_rng(7)
    t = np.arange(int(SR * dur)) / SR
    w = rng.uniform(-1, 1, len(t)) * np.exp(-t / decay) * vol
    return np.convolve(w, np.ones(24) / 24, mode="same")


def synth_music(mood: str, out_path: Path, seconds: int = 40):
    cfg = MOODS.get(mood, MOODS["devotional"])
    beat = 60.0 / cfg["bpm"]
    total = int(SR * seconds)
    mix = np.zeros(total)
    root = cfg["root"]
    scale = cfg["scale"]

    if cfg["drone"]:
        t = np.arange(total) / SR
        lfo = 0.5 + 0.5 * np.sin(2 * np.pi * 0.08 * t)
        drone = (np.sin(2 * np.pi * root * t) + 0.6 * np.sin(2 * np.pi * root * 1.5 * t)
                 + 0.25 * np.sin(2 * np.pi * root * 2.002 * t))
        mix += drone * 0.045 * (0.6 + 0.4 * lfo)

    step = int(SR * beat / 2)
    pos = 0
    k = 0
    while pos < total:
        deg = scale[(k * 3 + (1 if k % 3 else 0)) % len(scale)]
        oct = 2 if (k % 4 == 2) else 1
        freq = root * oct * (2 ** (deg / 12))
        note = _tone(freq, min(beat * 2.2, 2.5), vol=0.16, decay=beat * 1.4)
        end = min(pos + len(note), total)
        mix[pos:end] += note[: end - pos]
        if cfg["drums"] == "dhol" and k % 2 == 0:
            th = _tone(55, 0.3, vol=0.5, decay=0.09) + _noise_burst(0.12, vol=0.18)
            end2 = min(pos + len(th), total)
            mix[pos:end2] += th[: end2 - pos]
        elif cfg["drums"] == "pulse" and k % 4 == 0:
            th = _tone(70, 0.4, vol=0.3, decay=0.15)
            end2 = min(pos + len(th), total)
            mix[pos:end2] += th[: end2 - pos]
        elif cfg["drums"] == "creak" and k % 8 == 5:
            cr = _noise_burst(0.5, vol=0.10, decay=0.18)
            end2 = min(pos + len(cr), total)
            mix[pos:end2] += cr[: end2 - pos]
        elif cfg["drums"] == "soft" and k % 4 == 2:
            tk = _noise_burst(0.06, vol=0.05)
            end2 = min(pos + len(tk), total)
            mix[pos:end2] += tk[: end2 - pos]
        pos += step
        k += 1

    peak = np.max(np.abs(mix)) or 1.0
    mix = mix / peak * 0.85
    stereo = np.stack([mix, mix], axis=1)
    pcm = (stereo * 32767).astype(np.int16)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(pcm.tobytes())
    return out_path


def render_hook_card(text: str, out_png: Path):
    """Bold hook title card overlaid on the first seconds (clarity + curiosity)."""
    W, H = canvas()
    font = font_for_text(text, 64)
    max_w = W - 160
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if font.getlength(trial) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    lines = lines[:4]
    lh = int(64 * 1.3)
    h = lh * len(lines) + 60
    card = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([20, 8, W - 20, h - 8], radius=26, fill=(9, 10, 15, 190))
    y = 30
    for ln in lines:
        d.text((W // 2, y), ln, font=font, fill=(251, 191, 36, 255), anchor="ma",
               stroke_width=8, stroke_fill=(0, 0, 0, 255))
        y += lh
    out_png.parent.mkdir(parents=True, exist_ok=True)
    card.save(out_png)
    return out_png


def _kenburns_expr(camera: str, frames: int, rate_mult: float = 1.0):
    rate = 0.14 * max(0.5, min(2.5, rate_mult)) / max(frames, 1)
    cx = "iw/2-(iw/zoom/2)"
    cy = "ih/2-(ih/zoom/2)"
    if camera == "zoom_out":
        return f"max(1.15-{rate}*on,1.0)", cx, cy
    if camera == "pan_left":
        return "1.12", f"(iw-iw/zoom)*on/{frames}", cy
    if camera == "pan_right":
        return "1.12", f"(iw-iw/zoom)*(1-on/{frames})", cy
    if camera == "static":
        return "1.06", cx, cy
    if camera == "tilt_up":
        return "1.12", cx, f"(ih-ih/zoom)*(1-on/{frames})"
    if camera == "tilt_down":
        return "1.12", cx, f"(ih-ih/zoom)*on/{frames}"
    return f"1+{rate}*on", cx, cy  # zoom_in


async def make_segment_clip(frame: Path, narration: Path, caption: Path, out: Path,
                            camera: str, dur: float, rate_mult: float = 1.0,
                            hook_card: Path = None, silence_pad: float = 0.0,
                            voice_volume: float = 1.0, caption_pos: str = "bottom"):
    out.parent.mkdir(parents=True, exist_ok=True)
    W, H = canvas()
    frame = await asyncio.to_thread(plate_for, frame)
    frames = max(30, round(dur * FPS))
    z, x, y = _kenburns_expr(camera or "zoom_in", frames, rate_mult)
    fade_out = max(0.0, dur - 0.35)
    # Voice level: per-channel multiplier applied before the final mix.
    # The final loudness normalization (in mix_music) brings the whole mix to
    # -16 LUFS; voice_volume shifts the balance toward voice vs. music bed.
    # Clamped to 0.25..3.0 so a bad config value can't silence or clip.
    _vv = max(0.25, min(3.0, float(voice_volume or 1.0)))
    base_af = "apad" if silence_pad <= 0 else f"adelay={int(silence_pad * 1000)}|{int(silence_pad * 1000)},apad"
    af = f"{VOICE_POLISH}{base_af},volume={_vv:.3f}"
    fc = (
        f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
        f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={W}x{H}:fps={FPS},"
        f"eq=saturation=1.14:contrast=1.05,vignette=PI/5,"
        f"fade=t=in:st=0:d=0.25,fade=t=out:st={fade_out:.2f}:d=0.32[bg]"
    )
    inputs = ["-i", str(frame)]
    if narration and Path(narration).exists():
        inputs += ["-i", str(narration)]
    else:  # silent slide — synthetic silent track keeps the concat muxer happy
        inputs += ["-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate={SR}"]
    fc, idx = _caption_overlay(fc, inputs, 2, caption, caption_pos)
    vmap = "[v]"
    if hook_card and Path(hook_card).exists():
        fc += f";[{idx}:v]scale={W}:-1[hook];[v][hook]overlay=(W-w)/2:{int(H * 0.078)}:enable='lte(t,2.6)'[v2]"
        vmap = "[v2]"
        inputs += ["-i", str(hook_card)]
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-y", *inputs,
        "-filter_complex", fc, "-map", vmap, "-map", "1:a", "-af", af,
        "-t", f"{dur:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        str(out) + ".tmp.mp4", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg clip failed: {err.decode()[-600:]}")
    os.replace(str(out) + ".tmp.mp4", str(out))


async def run_ffmpeg(*args):
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {err.decode()[-600:]}")


def frame_size(path: Path) -> tuple:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    w, h = out.stdout.strip().split(",")[:2]
    return int(w), int(h)


async def watermark(video: Path, logo: Path, width_frac: float = 0.09, opacity: float = 0.65,
                    position: str = "top_right", margin_frac: float = 0.02):
    """Stamp the channel logo (transparent PNG) on every frame, in place (owner 2026-10-26: copyright protection against
    re-posting). Sized to the frame width so 16:9 and 9:16 get the same look; audio is copied untouched."""
    w, h = frame_size(video)
    lw = max(48, int(w * width_frac)) // 2 * 2
    m = max(8, int(min(w, h) * margin_frac))
    x = {"top_right": f"W-w-{m}", "bottom_right": f"W-w-{m}", "top_left": f"{m}", "bottom_left": f"{m}"}[position]
    y = {"top_right": f"{m}", "top_left": f"{m}", "bottom_right": f"H-h-{m}", "bottom_left": f"H-h-{m}"}[position]
    tmp = Path(str(video) + ".wm.mp4")
    await run_ffmpeg("ffmpeg", "-y", "-i", str(video), "-i", str(logo), "-filter_complex",
                     f"[1:v]scale={lw}:-1,format=rgba,colorchannelmixer=aa={opacity:.2f}[wm];[0:v][wm]overlay={x}:{y}:format=auto",
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                     "-c:a", "copy", "-movflags", "+faststart", str(tmp))
    os.replace(tmp, video)


async def concat_clips(clips, out: Path, transition: float = 0.0, grade: str = ""):
    """Join scene clips. transition > 0: video dissolve + audio crossfade of that length at every boundary (inside each
    scene's ~0.6 s silent tail, so narration never overlaps)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if transition > 0 and len(clips) > 1:
        return await _concat_dissolve(clips, out, transition, grade)
    inputs, parts = [], []
    n = len(clips)
    for c in clips:
        inputs += ["-i", str(c)]
    pads = []
    for i, c in enumerate(clips):  # video padded/trimmed to each clip's full length (older clips end video early)
        pads.append(f"[{i}:v]fps={FPS},tpad=stop_mode=clone:stop_duration=30,trim=duration={ffprobe_duration(c):.3f},"
                    f"setpts=PTS-STARTPTS[p{i}];")
        parts.append(f"[p{i}][{i}:a]")
    fc = "".join(pads) + "".join(parts) + f"concat=n={n}:v=1:a=1[{'v0' if grade else 'v'}][a]" + (f";[v0]{grade}[v]" if grade else "")
    await run_ffmpeg("ffmpeg", "-y", *inputs, "-filter_complex", fc,
                     "-map", "[v]", "-map", "[a]",
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                     "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                     str(out))


async def _concat_dissolve(clips, out: Path, t: float, grade: str = ""):
    inputs = sum([["-i", str(c)] for c in clips], [])
    durs = [ffprobe_duration(c) for c in clips]
    t = min(t, min(durs) / 3)
    # every video stream padded/trimmed to its clip's full length (older clips end their video before the narration)
    fc = [f"[{i}:v]fps={FPS},tpad=stop_mode=clone:stop_duration=30,trim=duration={d:.3f},setpts=PTS-STARTPTS,fps={FPS}[n{i}]"
          for i, d in enumerate(durs)]
    v, a, offset = "[n0]", "[0:a]", 0.0
    for i in range(1, len(clips)):
        offset += durs[i - 1] - t
        fc.append(f"{v}[n{i}]xfade=transition=fade:duration={t:.3f}:offset={offset:.3f}[v{i}]")
        fc.append(f"{a}[{i}:a]acrossfade=d={t:.3f}:c1=tri:c2=tri[a{i}]")
        v, a = f"[v{i}]", f"[a{i}]"
    if grade:
        fc.append(f"{v}{grade}[vg]")
        v = "[vg]"
    await run_ffmpeg("ffmpeg", "-y", *inputs, "-filter_complex", ";".join(fc), "-map", v, "-map", a,
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                     "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", str(out))


def synth_ambience(mood: str, out_path: Path, seconds: int = 40):
    """Low-level ambience bed (air/room tone) per mood — mixed quietly under music."""
    rng = np.random.default_rng(11)
    total = int(SR * seconds)
    t = np.arange(total) / SR
    noise = rng.uniform(-1, 1, total)
    kernel = np.ones(220) / 220
    noise = np.convolve(noise, kernel, mode="same")
    lfo = 0.5 + 0.5 * np.sin(2 * np.pi * 0.05 * t)
    drone_f = {"devotional": 196, "suspense": 98, "horror": 55, "moral": 261.6,
               "action": 110, "sad": 165, "happy": 220}.get(mood, 110)
    tone = 0.15 * np.sin(2 * np.pi * drone_f * t) * lfo
    bed = (noise * 0.5 + tone) * 0.35
    pcm = (np.stack([bed, bed], axis=1) * 32767 * 0.5).astype(np.int16)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(pcm.tobytes())
    return out_path


# Music ducking: the bed dips ~9 dB while the narrator speaks and swells back in pauses (sidechain on the voice track).
_DUCK = "sidechaincompress=threshold=0.025:ratio=7:attack=60:release=550:makeup=1"


async def mix_music(video: Path, music: Path, out: Path, total: float, volume: float = 0.16,
                    ambience: Path = None, duck: bool = True):
    out.parent.mkdir(parents=True, exist_ok=True)
    fade_start = max(0.0, total - 2.5)
    # a louder bed is fine when it ducks under speech, so the user's level is lifted slightly
    bed = min(0.5, volume * 1.6) if duck else volume
    if ambience and Path(ambience).exists():
        fc = (
            f"[2:a]volume=0.06[a1];"
            f"[1:a]volume={bed},afade=t=in:st=0:d=1.5,afade=t=out:st={fade_start:.2f}:d=2.4[m0];"
            + (f"[0:a]asplit[vo][sc];[m0][sc]{_DUCK}[m];" if duck else "[0:a]anull[vo];[m0]anull[m];")
            + f"[vo][m][a1]amix=inputs=3:duration=first:normalize=0[amixed];"
            f"[amixed]{_LOUDNORM_FILTER}[a]"
        )
        await run_ffmpeg(
            "ffmpeg", "-y", "-i", str(video), "-stream_loop", "-1", "-i", str(music),
            "-stream_loop", "-1", "-i", str(ambience),
            "-filter_complex", fc, "-map", "0:v", "-map", "[a]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", str(out))
    else:
        fc = (
            f"[1:a]volume={bed},afade=t=in:st=0:d=1.5,afade=t=out:st={fade_start:.2f}:d=2.4[m0];"
            + (f"[0:a]asplit[vo][sc];[m0][sc]{_DUCK}[m];" if duck else "[0:a]anull[vo];[m0]anull[m];")
            + f"[vo][m]amix=inputs=2:duration=first:normalize=0[amixed];"
            f"[amixed]{_LOUDNORM_FILTER}[a]"
        )
        await run_ffmpeg(
            "ffmpeg", "-y", "-i", str(video), "-stream_loop", "-1", "-i", str(music),
            "-filter_complex", fc, "-map", "0:v", "-map", "[a]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", str(out))


def render_endcard(channel_name: str, cta: str, out_png: Path):
    W, H = canvas()
    cy = H // 2
    img = Image.new("RGB", (W, H), (9, 10, 15))
    d = ImageDraw.Draw(img)
    for yy in range(H):
        k = yy / H
        d.line([(0, yy), (W, yy)], fill=(int(9 + 24 * k), int(10 + 18 * k), int(15 + 40 * k)))
    bh = min(340, int(H * 0.40))   # the box fits a 16:9 frame too (the button sat on its border at 1280x720/1920x1080)
    d.rounded_rectangle([70, cy - bh, W - 70, cy + bh], radius=48, outline=(245, 158, 11), width=6)
    serif = None
    for p in ["/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]:
        if Path(p).exists():
            serif = ImageFont.truetype(p, 74)
            break
    body = font_for_text(channel_name + cta, 44)
    k = bh / 340
    d.text((W // 2, cy - int(200 * k)), channel_name, font=serif or body, fill=(251, 191, 36), anchor="mm")
    d.text((W // 2, cy - int(85 * k)), "─" * 14, font=body, fill=(245, 158, 11, 120), anchor="mm")
    d.text((W // 2, cy + int(20 * k)), cta[:90], font=body, fill=(248, 250, 252), anchor="mm")
    d.rounded_rectangle([W // 2 - 240, cy + bh - 150, W // 2 + 240, cy + bh - 40], radius=55, fill=(245, 158, 11))
    d.text((W // 2, cy + bh - 95), "SUBSCRIBE", font=serif or body, fill=(9, 10, 15), anchor="mm")
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)
    return out_png


EMOJI_FONT = "/usr/share/fonts/google-noto-emoji/NotoEmoji-Regular.ttf"


def render_tagline_card(text: str, out_png: Path, source: str = ""):
    """The closing tagline card every video ends with (owner 2026-10-25): devotional saffron-to-maroon gradient, the
    Devanagari line wrapped in the centre, emojis drawn from Noto Emoji in gold underneath."""
    import re as _re
    W, H = canvas()
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for yy in range(H):
        k = yy / H
        d.line([(0, yy), (W, yy)], fill=(int(120 - 70 * k), int(40 - 25 * k), int(10 + 10 * k)))
    emo = "".join(ch for ch in text if ord(ch) > 0x2700 and ch != "\uFE0F")
    words = _re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text).split()
    size = max(34, min(64, int(W / 18)))
    font = font_for_text(" ".join(words), size)
    lines, cur = [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=font) > W * 0.82 and cur:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    lh = int(size * 1.55)
    top = H // 2 - (len(lines) * lh) // 2 - (lh // 2 if emo else 0)
    pad = int(size * 0.9)
    d.rounded_rectangle([int(W * 0.06), top - pad, int(W * 0.94), top + len(lines) * lh + (lh if emo else 0) + pad // 2],
                        radius=40, outline=(245, 190, 60), width=4)
    for k, ln in enumerate(lines):
        d.text((W // 2, top + k * lh + lh // 2), ln, font=font, fill=(255, 244, 214), anchor="mm",
               stroke_width=2, stroke_fill=(60, 20, 5))
    if emo and Path(EMOJI_FONT).exists():
        ef = ImageFont.truetype(EMOJI_FONT, int(size * 1.2))
        d.text((W // 2, top + len(lines) * lh + lh // 2), " ".join(emo), font=ef, fill=(250, 200, 70), anchor="mm")
    if source:  # "📖 श्रीमद्भागवत महापुराण · प्रथम स्कन्ध · अध्याय 10–11" under the box, smaller, gold (wrapped on narrow 9:16)
        sf = font_for_text(source, max(24, int(size * 0.55)))
        bits, cur, rows = source.split(" · "), "", []
        for b in bits:
            t = f"{cur} · {b}" if cur else b
            if d.textlength(t, font=sf) > W * 0.88 and cur:
                rows.append(cur)
                cur = b
            else:
                cur = t
        rows.append(cur)
        y0 = top + len(lines) * lh + (lh if emo else 0) + pad // 2 + int(size * 1.0)
        for k, row in enumerate(rows):
            d.text((W // 2, y0 + k * int(size * 0.8)), row, font=sf, fill=(250, 205, 90), anchor="mm",
                   stroke_width=2, stroke_fill=(60, 20, 5))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)
    return out_png


async def make_voiced_card_clip(img_png: Path, audio: Path, out: Path, tail: float = 0.9):
    """A still card for as long as its narration lasts (+ a short tail), fading in and out."""
    dur = (ffprobe_duration(audio) or 4.0) + tail
    await run_ffmpeg(
        "ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-i", str(img_png), "-i", str(audio),
        "-t", f"{dur:.2f}", "-vf", f"fade=t=in:st=0:d=0.4,fade=t=out:st={max(0, dur - 0.5):.2f}:d=0.45",
        "-af", f"apad,afade=t=in:st=0:d=0.1,afade=t=out:st={max(0, dur - 0.4):.2f}:d=0.35",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-r", str(FPS), str(out))


async def make_endcard_clip(img_png: Path, out: Path, seconds: float = 3.2):
    await run_ffmpeg(
        "ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-i", str(img_png),
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
        "-t", f"{seconds:.2f}", "-vf",
        f"fade=t=in:st=0:d=0.3,fade=t=out:st={max(0, seconds - 0.5):.2f}:d=0.45",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", "-r", str(FPS), str(out))


THUMB_FONT = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Mukta-ExtraBold.ttf"
THUMB_MAX_WORDS = 5


def thumb_words(text: str) -> str:
    """2-5 words for a thumbnail: what a phone viewer reads in a glance (owner 2026-11-21 review: the old thumbnails
    carried whole titles, the channel name and a dark stripe)."""
    words = re.sub(r"[|#\"“”]", " ", str(text or "")).split()
    return " ".join(words[:THUMB_MAX_WORDS])


def _thumb_font(text: str, size: int):
    if THUMB_FONT.exists() and script_of(text) in ("dev", "lat"):
        return ImageFont.truetype(str(THUMB_FONT), size, layout_engine=_LAYOUT)
    return font_for_text(text, size)


def _thumb_lines(text: str, size: int, max_w: int):
    font = _thumb_font(text, size)
    words = text.split()
    if len(words) >= 3 and font.getlength(text) > max_w * 0.8:  # two balanced lines read faster than one long one
        best = min(range(1, len(words)), key=lambda k: abs(font.getlength(" ".join(words[:k]))
                                                          - font.getlength(" ".join(words[k:]))))
        return font, [" ".join(words[:best]), " ".join(words[best:])]
    return font, [text]


def overlay_title_on_image(base_img: Path, title: str, subtitle: str, out_path: Path):
    """YouTube thumbnail: the picture graded for a small screen, 2-5 big words in a heavy outlined face, placed in the
    calmer half (top or bottom) over a soft gradient. `subtitle` (the channel name) is no longer drawn — it took the
    best space and YouTube shows the channel under every thumbnail anyway."""
    from PIL import ImageEnhance, ImageFilter, ImageStat

    W, H = canvas()
    img = Image.open(plate_for(base_img)).convert("RGB")
    if img.size != (W, H):  # close enough in shape: centre-crop to the canvas
        k = max(W / img.width, H / img.height)
        img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
        x, y = (img.width - W) // 2, (img.height - H) // 2
        img = img.crop((x, y, x + W, y + H))
    img = ImageEnhance.Contrast(img).enhance(1.12)
    img = ImageEnhance.Color(img).enhance(1.15)
    img = ImageEnhance.Sharpness(img).enhance(1.2)
    # vignette: the eye goes to the lit centre (the face)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).ellipse([-W * 0.15, -H * 0.2, W * 1.15, H * 1.2], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(min(W, H) // 6))
    img = Image.composite(img, ImageEnhance.Brightness(img).enhance(0.55), mask)

    text = thumb_words(title)
    if text:
        band = int(H * 0.36)
        edges = img.convert("L").filter(ImageFilter.FIND_EDGES)
        busy = lambda box: ImageStat.Stat(edges.crop(box)).mean[0]
        top = busy((0, 0, W, band)) <= busy((0, H - band, W, H))  # text where the picture has the least detail
        size = int(min(W, H) * (0.16 if W >= H else 0.11))
        max_w = int(W * 0.9)
        font, lines = _thumb_lines(text, size, max_w)
        while size > 40 and max(font.getlength(ln) for ln in lines) > max_w:
            size = int(size * 0.92)
            font, lines = _thumb_lines(text, size, max_w)
        lh = int(size * 1.08)
        block = lh * len(lines)
        grad = Image.new("L", (1, 256))
        for v in range(256):
            grad.putpixel((0, v), int(185 * (1 - v / 255) ** 1.6))
        shade = grad.resize((W, block + int(H * 0.12)))
        if not top:
            shade = shade.transpose(Image.FLIP_TOP_BOTTOM)
        sy = 0 if top else H - shade.height
        img.paste(Image.new("RGB", (W, shade.height), (0, 0, 0)), (0, sy), shade)
        d = ImageDraw.Draw(img)
        y = int(H * 0.04) if top else H - int(H * 0.05) - block
        stroke = max(6, size // 11)
        colours = [(255, 214, 10), (255, 255, 255)]  # first line saffron-yellow, second white
        for k, ln in enumerate(lines):
            d.text((W // 2 + stroke // 2, y + stroke // 2), ln, font=font, fill=(0, 0, 0), anchor="ma",
                   stroke_width=stroke, stroke_fill=(0, 0, 0))  # drop shadow
            d.text((W // 2, y), ln, font=font, fill=colours[k % 2], anchor="ma",
                   stroke_width=stroke, stroke_fill=(0, 0, 0))
            y += lh
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out_path, quality=92)
    return out_path


# ---------- expressive narration helpers (stitch + humanize) ----------
HUMANIZE_TEMPO = {"slow": 0.94, "medium": 1.0, "fast": 1.06}
ECHO_EMOTIONS = ("sad", "suspense", "horror", "mystery", "ghost", "melancholy", "eerie")


def _has_audio_stream(path: Path) -> bool:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    return bool(out.stdout.strip())


async def stitch_video_clip(src: Path, out: Path, dur: float):
    """User-uploaded clip → canvas-normalized, original audio kept (or silence), looped/trimmed to dur."""
    out.parent.mkdir(parents=True, exist_ok=True)
    fade_out = max(0.0, dur - 0.35)
    sw, sh = _media_size(src)
    vf = (f"[0:v]null[src];{_fit_chain('src', 'fit', sw, sh)};[fit]fps={FPS},"
          f"eq=saturation=1.08:contrast=1.03,"
          f"fade=t=in:st=0:d=0.25,fade=t=out:st={fade_out:.2f}:d=0.32")
    args = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(src)]
    if _has_audio_stream(src):
        args += ["-filter_complex", vf + "[v]", "-af", "apad", "-map", "[v]", "-map", "0:a"]
    else:
        args += ["-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate={SR}",
                 "-shortest", "-filter_complex", vf + "[v]", "-map", "[v]", "-map", "1:a"]
    args += ["-t", f"{dur:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
             str(out) + ".tmp.mp4"]
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg stitch clip failed: {err.decode()[-600:]}")
    os.replace(str(out) + ".tmp.mp4", str(out))


async def humanize_audio(src: Path, dst: Path, direction: str = "", speed: float = 1.0) -> float:
    """Prosody post-processing so free/local TTS stops sounding monotonic:
    per-emotion tempo, gentle echo for suspense/sad moods, dynamic-range compression."""
    d = (direction or "").lower()
    pace = next((p for p in ("slow", "medium", "fast") if f"{p} pace" in d), "medium")
    tempo = HUMANIZE_TEMPO[pace] * max(0.5, min(2.0, speed or 1.0))
    filters = [f"atempo={max(0.5, min(2.0, tempo)):.3f}",
               "acompressor=threshold=-26dB:ratio=3:attack=8:release=180:makeup=2"]
    if any(e in d for e in ECHO_EMOTIONS):
        filters.append("aecho=0.7:0.28:45:0.22")
    filters.append("alimiter=limit=0.97")
    tmp = Path(f"{dst}.hum{dst.suffix or '.wav'}")
    try:
        codec = ["-c:a", "libmp3lame", "-q:a", "2"] if dst.suffix == ".mp3" else ["-c:a", "pcm_s16le"]
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", str(src), "-af", ",".join(filters),
            "-ar", "44100", "-ac", "2", *codec, str(tmp),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        _, err = await proc.communicate()
        if proc.returncode != 0:
            print(f"[media] humanize skipped: {err.decode()[-140:]}", flush=True)
            tmp.unlink(missing_ok=True)
            return ffprobe_duration(src)
        os.replace(tmp, dst)
        return ffprobe_duration(dst)
    except Exception:
        tmp.unlink(missing_ok=True)
        return ffprobe_duration(src)

