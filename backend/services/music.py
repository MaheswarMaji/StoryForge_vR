"""Background music: a curated royalty-free library (media/music_library/<mood>/) with the synthesized beds as fallback.

The owner adds tracks (Admin → Music library) together with their licence; only tracks with a recorded licence are used.
story.render.music: "auto" (library track for the scene mood, else synth), "synth", "none", or "lib:<mood>/<file>".
"""
import asyncio
import hashlib
import json
from pathlib import Path

from services import media
from services.ocr import MEDIA_ROOT

LIBRARY = MEDIA_ROOT / "music_library"
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".ogg"}
MOODS = tuple(media.MOODS)


def _meta_path(track: Path) -> Path:
    return track.with_suffix(track.suffix + ".json")


def list_tracks(mood: str = "") -> list:
    out = []
    for d in sorted(LIBRARY.glob("*")) if LIBRARY.exists() else []:
        if not d.is_dir() or (mood and d.name != mood):
            continue
        for f in sorted(d.iterdir()):
            if f.suffix.lower() not in AUDIO_EXT:
                continue
            try:
                meta = json.loads(_meta_path(f).read_text())
            except (OSError, ValueError):
                meta = {}
            out.append({"id": f"lib:{d.name}/{f.name}", "mood": d.name, "file": f.name,
                        "title": meta.get("title") or f.stem, "license": meta.get("license", ""),
                        "source": meta.get("source", ""), "duration": meta.get("duration"),
                        "attribution": meta.get("attribution", ""),
                        "url": f"/api/media/music_library/{d.name}/{f.name}"})
    return out


def _resolve_lib(track_id: str):
    rel = track_id[4:]
    p = (LIBRARY / rel).resolve()
    if LIBRARY.resolve() in p.parents and p.exists() and p.suffix.lower() in AUDIO_EXT:
        return p
    return None


async def _synth(mood: str):
    music = MEDIA_ROOT / "music" / f"{mood}.wav"
    if not music.exists():
        await asyncio.to_thread(media.synth_music, mood, music)
    ambience = MEDIA_ROOT / "music" / f"{mood}_amb.wav"
    if not ambience.exists():
        await asyncio.to_thread(media.synth_ambience, mood, ambience)
    return music, ambience


async def pick(story_id: str, mood: str, choice: str = "auto"):
    """(music_path | None, ambience_path | None)."""
    mood = mood if mood in media.MOODS else "devotional"
    if choice == "none":
        return None, None
    if choice.startswith("lib:"):
        p = _resolve_lib(choice)
        if p:
            return p, None
        choice = "auto"
    if choice == "auto":
        from services import licensing
        tracks = [t for t in list_tracks(mood) if t["license"]
                  and (not licensing.free_only() or licensing.needs_no_credit(t["license"]))]
        if tracks:  # stable per story, varied across stories
            t = tracks[int(hashlib.sha1(story_id.encode()).hexdigest(), 16) % len(tracks)]
            p = _resolve_lib(t["id"])
            if p:
                return p, None
    return await _synth(mood)


def track_info(path: Path) -> dict:
    """{"id", "title", "attribution"} for a library track ({} for generated music)."""
    try:
        rel = Path(path).resolve().relative_to(LIBRARY.resolve())
    except ValueError:
        return {}
    t = next((t for t in list_tracks(rel.parts[0]) if t["file"] == rel.name), None)
    return {"id": t["id"], "title": t["title"], "attribution": t["attribution"]} if t else {}


async def mix(story_id: str, mood: str, choice: str, main: Path, out: Path, volume: float) -> dict:
    """Mix the chosen bed under `main` into `out` (ducked under the voice). Returns the library track's info
    (title + required credit line) or {} for generated / no music."""
    total = media.ffprobe_duration(main)
    music, ambience = await pick(story_id, mood, choice)
    if not music:
        await media.run_ffmpeg("ffmpeg", "-y", "-i", str(main), "-af", media._LOUDNORM_FILTER, "-c:v", "copy",
                               "-c:a", "aac", "-b:a", "192k", "-ar", "44100", str(out))
        return {}
    await media.mix_music(main, music, out, total, volume, ambience=ambience)
    return track_info(music)
