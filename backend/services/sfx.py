"""Scene sound effects (roadmap #5, after OpenArt's audio layer): an ambience/foley bed timed to each scene, mixed
under the narration and above the music.

Each script chunk may carry "sfx": [tags] (the script writer picks from TAGS); scenes without tags get them from
keywords in their visual text. Sounds come from the SFX library (media/sfx_library/<tag>/*.wav|mp3, admin uploads,
licence recorded like music) and otherwise from a small procedural synthesiser (numpy; cached per tag), so every tag
always has a sound and nothing needs a network. Render option "sfx": auto | off.
"""
import re
from pathlib import Path

import numpy as np

from services.ocr import MEDIA_ROOT

SR = 44100
LIBRARY = MEDIA_ROOT / "sfx_library"
CACHE = MEDIA_ROOT / "sfx_cache"

# tag → (keywords that imply it, gain); vocabulary and collector queries live in services/sfx_catalog
from services.sfx_catalog import CATALOG, ONESHOT

TAGS = {t: (v[0], v[1]) for t, v in CATALOG.items()}
# tags the procedural synthesiser can make when the library has no recording
SYNTH_TAGS = {"wind", "fire", "rain", "thunder", "rumble", "river", "ocean", "birds", "night", "bells", "conch", "drums",
              "crowd", "battle", "roar", "footsteps", "hooves"}
MAX_PER_SCENE = 2


def tags_for(chunk: dict) -> list:
    given = [t for t in (chunk.get("sfx") or []) if isinstance(t, str) and t in TAGS and available(t)]
    if given or "sfx" in chunk and chunk.get("sfx") == []:
        return given[:MAX_PER_SCENE]
    text = f"{chunk.get('visual', '')} {chunk.get('video_prompt', '')}".lower()
    hits = [t for t, (kw, _) in TAGS.items() if re.search(kw, text) and available(t)]
    return hits[:MAX_PER_SCENE]


def available(tag: str) -> bool:
    """A tag can be placed when the library has a recording or the synthesiser has a recipe."""
    return tag in SYNTH_TAGS or bool(library_files(tag))


# ---------- procedural synthesis (fallback when the library has no file for a tag) ----------
def _lp(x, cutoff):
    from scipy.signal import butter, sosfilt
    return sosfilt(butter(2, cutoff, "lowpass", fs=SR, output="sos"), x)


def _bp(x, lo, hi):
    from scipy.signal import butter, sosfilt
    return sosfilt(butter(2, [lo, hi], "bandpass", fs=SR, output="sos"), x)


def _hp(x, cutoff):
    from scipy.signal import butter, sosfilt
    return sosfilt(butter(2, cutoff, "highpass", fs=SR, output="sos"), x)


def _brown(n, rng):
    b = np.cumsum(rng.standard_normal(n))
    b -= _lp(b, 0.5)  # remove drift
    return b / (np.abs(b).max() + 1e-9)


def _pink(n, rng):
    f = np.fft.rfftfreq(n, 1 / SR)
    spec = (rng.standard_normal(len(f)) + 1j * rng.standard_normal(len(f))) / np.sqrt(np.maximum(f, 20))
    x = np.fft.irfft(spec, n)
    return x / (np.abs(x).max() + 1e-9)


def _lfo(n, rate, rng, depth=0.5):
    t = np.arange(n) / SR
    slow = sum(np.sin(2 * np.pi * rate * k * t + rng.uniform(0, 6.28)) / k for k in (1, 2.3, 3.7))
    return 1 - depth + depth * (slow - slow.min()) / (np.ptp(slow) + 1e-9)


def _events(n, every, rng, make):
    out = np.zeros(n)
    pos = int(rng.uniform(0, every) * SR)
    while pos < n:
        ev = make(rng)
        end = min(n, pos + len(ev))
        out[pos:end] += ev[: end - pos]
        pos += int(rng.uniform(0.5, 1.5) * every * SR)
    return out


def _decay(sec, tau):
    return np.exp(-np.arange(int(sec * SR)) / (tau * SR))


def synth(tag: str, seconds: float = 20.0, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    if tag == "wind":
        x = _bp(_pink(n, rng), 150, 900) * _lfo(n, 0.12, rng, 0.8)
    elif tag == "fire":
        crackle = _events(n, 0.07, rng, lambda r: _bp(r.standard_normal(int(0.02 * SR)), 1200, 5000) * _decay(0.02, 0.004) * r.uniform(0.2, 1))
        x = 0.9 * _lp(_brown(n, rng), 500) * _lfo(n, 0.4, rng, 0.4) + 0.45 * crackle / (np.abs(crackle).max() + 1e-9)
    elif tag == "rain":
        drops = _events(n, 0.004, rng, lambda r: _bp(r.standard_normal(int(0.006 * SR)), 1500, 6000) * _decay(0.006, 0.0015) * r.uniform(0.1, 0.6))
        x = 0.7 * _bp(_pink(n, rng), 600, 7000) + 0.4 * drops / (np.abs(drops).max() + 1e-9)
    elif tag == "thunder":
        boom = lambda r: _lp(r.standard_normal(int(4 * SR)), 180) * _decay(4, 1.1) * (1 + 0.5 * np.sin(2 * np.pi * 3 * np.arange(int(4 * SR)) / SR))
        x = _events(n, 7.0, rng, boom)
    elif tag == "rumble":
        x = _lp(_brown(n, rng), 70) * _lfo(n, 0.25, rng, 0.6)
    elif tag == "river":
        x = _bp(_pink(n, rng), 300, 2500) * _lfo(n, 0.5, rng, 0.25)
    elif tag == "ocean":
        x = _bp(_pink(n, rng), 120, 1800) * (0.15 + 0.85 * (0.5 + 0.5 * np.sin(2 * np.pi * 0.1 * t)) ** 2)
    elif tag == "birds":
        def chirp(r):
            d = r.uniform(0.06, 0.16); k = np.arange(int(d * SR)) / SR; f0 = r.uniform(2500, 4500)
            return np.sin(2 * np.pi * (f0 * k + r.uniform(-8000, 8000) * k * k)) * np.sin(np.pi * k / d) * r.uniform(0.3, 1)
        x = _events(n, 0.45, rng, chirp)
    elif tag == "night":
        gate = (np.sin(2 * np.pi * 14 * t) > 0.3) * (np.sin(2 * np.pi * 0.6 * t) > -0.2)
        x = np.sin(2 * np.pi * 4600 * t) * _lp(gate.astype(float), 60) * 0.6
    elif tag == "bells":
        def bell(r):
            f = r.choice([660, 784, 880]); k = np.arange(int(3.5 * SR)) / SR
            return sum(a * np.sin(2 * np.pi * f * m * k) for m, a in ((1, 1), (2.0, 0.5), (2.76, 0.35), (5.4, 0.15))) * np.exp(-k / 0.9)
        x = _events(n, 2.8, rng, bell)
    elif tag == "conch":
        k = t[: int(4 * SR)]
        f = 330 * (1 + 0.006 * np.sin(2 * np.pi * 5 * k))
        ph = 2 * np.pi * np.cumsum(f) / SR
        tone = sum(np.sin(m * ph) / m for m in range(1, 8)) * np.minimum(1, k / 0.6) * np.minimum(1, (4 - k) / 0.8)
        x = np.zeros(n); x[: len(tone)] = _lp(tone, 2500)
    elif tag == "drums":
        def thump(r):
            k = np.arange(int(0.35 * SR)) / SR
            return np.sin(2 * np.pi * (60 + 90 * np.exp(-k / 0.03)) * k) * np.exp(-k / 0.12) * r.uniform(0.6, 1)
        x = np.zeros(n)
        for i, beat in enumerate(np.arange(0, seconds, 0.5)):
            ev = thump(rng) * (1 if i % 2 == 0 else 0.6); p = int(beat * SR)
            x[p:p + len(ev)] += ev[: n - p]
    elif tag == "crowd":
        x = sum(_bp(rng.standard_normal(n), 250, 2500) * _lfo(n, rng.uniform(3, 6), rng, 0.9) for _ in range(6))
    elif tag == "battle":
        def clash(r):
            k = np.arange(int(0.6 * SR)) / SR; f = r.uniform(900, 2200)
            return sum(np.sin(2 * np.pi * f * m * k) for m in (1, 1.47, 2.09, 2.83)) * np.exp(-k / 0.12) * r.uniform(0.4, 1)
        x = 0.7 * _events(n, 0.9, rng, clash) + 0.3 * _lp(_brown(n, rng), 120)
    elif tag == "roar":
        k = t[: int(2.5 * SR)]
        f = 90 + 25 * np.sin(2 * np.pi * 1.3 * k)
        ph = 2 * np.pi * np.cumsum(f) / SR
        growl = (sum(np.sin(m * ph) / m for m in range(1, 12)) * (0.6 + 0.4 * rng.standard_normal(len(k)) ** 2)
                 * np.sin(np.pi * k / 2.5) ** 0.5)
        x = np.zeros(n); x[int(0.3 * SR): int(0.3 * SR) + len(growl)] = _lp(growl, 1400)
    elif tag == "footsteps":
        step = lambda r: _lp(r.standard_normal(int(0.09 * SR)), 500) * _decay(0.09, 0.02)
        x = _events(n, 0.55, rng, step)
    elif tag == "hooves":
        def gallop(r):
            out = np.zeros(int(0.5 * SR))
            for off in (0, 0.09, 0.2):
                ev = _lp(r.standard_normal(int(0.06 * SR)), 900) * _decay(0.06, 0.012); p = int(off * SR)
                out[p:p + len(ev)] += ev
            return out
        x = _events(n, 0.5, rng, gallop)
    else:
        x = np.zeros(n)
    x = np.asarray(x, dtype=np.float64)
    peak = np.abs(x).max()
    return (x / peak * 0.8) if peak > 0 else x


def _load(path: Path) -> np.ndarray:
    """Any audio file → mono float at SR (via ffmpeg)."""
    import subprocess
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1",
                          "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, dtype=np.float32).astype(np.float64)
    peak = np.abs(x).max() if len(x) else 0
    return x / peak * 0.8 if peak > 0 else x


def library_files(tag: str) -> list:
    import json
    from services import licensing
    d = LIBRARY / tag
    files = sorted(p for p in d.glob("*") if p.suffix.lower() in (".wav", ".mp3", ".ogg", ".flac", ".m4a")) if d.exists() else []
    if licensing.free_only():  # attribution-free channel: public-domain / CC0 sounds only
        def _lic(p):
            try:
                return json.loads((d / f"{p.name}.json").read_text()).get("license", "")
            except (OSError, ValueError):
                return ""
        files = [p for p in files if licensing.needs_no_credit(_lic(p))]
    return files


def sound(tag: str, seed: int) -> tuple:
    """(samples, source) for a tag: a library file when there is one (stable per seed), else the synthesised loop."""
    files = library_files(tag)
    if files:
        f = files[seed % len(files)]
        try:
            return _load(f), f"library:{tag}/{f.name}"
        except Exception:
            pass
    if tag not in SYNTH_TAGS:
        return None, ""
    CACHE.mkdir(parents=True, exist_ok=True)
    cached = CACHE / f"{tag}.npy"
    if cached.exists():
        return np.load(cached), f"synth:{tag}"
    x = synth(tag).astype(np.float32)
    np.save(cached, x)
    return x.astype(np.float64), f"synth:{tag}"


def _fit(x: np.ndarray, n: int, fade: int) -> np.ndarray:
    if len(x) == 0:
        return np.zeros(n)
    reps = int(np.ceil(n / len(x)))
    y = np.tile(x, reps)[:n].copy()
    f = min(fade, n // 3)
    if f > 0:
        ramp = np.linspace(0, 1, f)
        y[:f] *= ramp
        y[-f:] *= ramp[::-1]
    return y


def build_bed(chunks: list, durations: list, out_wav: Path, seed: int = 0) -> list:
    """Write the full-length SFX bed (mono wav) aligned to the scene clips. Returns the placement report."""
    from scipy.io import wavfile
    total = int(sum(durations) * SR)
    bed = np.zeros(total)
    report, pos = [], 0
    for i, (chunk, dur) in enumerate(zip(chunks, durations)):
        n = int(dur * SR)
        placed = []
        for tag in tags_for(chunk or {}):
            x, src = sound(tag, seed + i)
            if x is None:
                continue
            if tag in ONESHOT:  # an event: once, shortly after the cut, never looped
                start = min(pos + int(0.4 * SR), total - 1)
                ev = x[: max(0, min(len(x), pos + n - start))] * TAGS[tag][1]
                bed[start:start + len(ev)] += ev
            else:
                bed[pos:pos + n] += _fit(x, n, int(0.5 * SR))[: total - pos] * TAGS[tag][1]
            placed.append(src)
        report.append({"scene": i, "sfx": placed})
        pos += n
    peak = np.abs(bed).max()
    if peak > 0.95:
        bed *= 0.95 / peak
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(out_wav, SR, (bed * 32767).astype(np.int16))
    return report


async def mix_into(story: dict, main: Path, out: Path, level: float = 1.0, overlap: float = 0.0) -> list:
    """main (concatenated scene clips) + scene-timed SFX bed → out. Returns the placement report ([] = nothing placed,
    out not written)."""
    import asyncio
    from services import media
    aid = story["_id"]
    chunks = ((story.get("script") or {}).get("chunks") or [])
    clips = sorted((MEDIA_ROOT / "clips" / aid).glob("*.mp4"))
    if not clips or not any(tags_for(c) for c in chunks[:len(clips)]):
        return []
    durations = [media.ffprobe_duration(c) for c in clips]
    if overlap > 0:  # scenes dissolve into each other: each boundary shortens the timeline by `overlap`
        durations = [d - (overlap if k < len(durations) - 1 else 0.0) for k, d in enumerate(durations)]
    bed = MEDIA_ROOT / "tmp" / f"{aid}-sfx.wav"
    seed = int(aid[-6:], 16) if re.fullmatch(r"[0-9a-f]{6}", aid[-6:] or "") else 0
    report = await asyncio.to_thread(build_bed, chunks[:len(clips)], durations, bed, seed)
    if not any(r["sfx"] for r in report):
        return []
    # SFX sit under the voice: a gentle sidechain duck keeps narration intelligible
    fc = (f"[1:a]volume={0.5 * max(0.0, min(2.0, level)):.3f}[s0];[0:a]asplit[vo][sc];"
          f"[s0][sc]sidechaincompress=threshold=0.03:ratio=4:attack=20:release=400[s];"
          f"[vo][s]amix=inputs=2:duration=first:normalize=0[a]")
    await media.run_ffmpeg("ffmpeg", "-y", "-i", str(main), "-i", str(bed), "-filter_complex", fc, "-map", "0:v", "-map", "[a]",
                           "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", str(out))
    bed.unlink(missing_ok=True)
    return report


def credits(report: list) -> list:
    """Licence-required credit lines (CC BY) of the library sounds used."""
    import json
    out = []
    for r in report:
        for src in r.get("sfx") or []:
            if not src.startswith("library:"):
                continue
            meta = LIBRARY / f"{src[len('library:'):]}.json"
            try:
                line = json.loads(meta.read_text()).get("attribution") or ""
            except (OSError, ValueError):
                line = ""
            if line and line not in out:
                out.append(line)
    return out


def summary(report: list) -> dict:
    return {"scenes": sum(1 for r in report if r["sfx"]), "placements": report, "credits": credits(report)}


def prompt_menu() -> str:
    return f'"sfx" (0-2 of {"|".join(TAGS)} — sounds actually heard in the scene; [] for none)'

