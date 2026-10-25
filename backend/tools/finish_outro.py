"""Re-make the ending of a finished video with the current channel name, the channel tagline (spoken + card) and a
fresh end card — for videos rendered before the tagline existed or before a channel rename (owner 2026-10-25:
"end each video with a tag line"; channel renamed to GD_Shrimad_Katha). The original is kept as <id>_before_outro.mp4.

  tools/finish_outro.py <story_id> [<story_id> ...]
"""
import asyncio
import os
import shutil
import sys
from pathlib import Path

B = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(B)); os.chdir(B)
import dotenv  # noqa: E402
dotenv.load_dotenv(B / ".env")

from db import db  # noqa: E402
import pipeline  # noqa: E402
from services import media, render_opts  # noqa: E402

END_CARD_S = 3.2   # media.make_endcard_clip default: every finished video ends with exactly this card


async def finish(sid: str):
    s = await db.stories.find_one({"_id": sid})
    ch = await db.channels.find_one({"_id": s.get("channel_id")}) or {}
    opts = render_opts.resolve(s, ch)
    media.set_canvas(opts["aspect"])
    final = pipeline.MEDIA_ROOT / "final" / f"{sid}.mp4"
    orig = pipeline.MEDIA_ROOT / "final" / f"{sid}_before_outro.mp4"
    legacy = pipeline.MEDIA_ROOT / "final" / f"{sid}_before_tagline.mp4"
    if not orig.exists():
        shutil.copy(legacy if legacy.exists() else final, orig)   # the untouched render (body + old end card)
    tmp = pipeline.MEDIA_ROOT / "tmp"
    body = tmp / f"{sid}-body.mp4"
    d = media.ffprobe_duration(orig)
    await media.run_ffmpeg("ffmpeg", "-y", "-i", str(orig), "-t", f"{d - END_CARD_S:.3f}", "-c:v", "libx264", "-preset",
                           "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
                           "-ac", "2", "-r", str(media.FPS), str(body))
    end_png, end_clip = tmp / f"{sid}-end.png", tmp / f"{sid}-end.mp4"
    await asyncio.to_thread(media.render_endcard, ch.get("name", "StoryForge"), ch.get("cta_text", "Subscribe"), end_png)
    await media.make_endcard_clip(end_png, end_clip)
    tag = await pipeline._tagline_clip(s, ch, opts, sid)
    await media.concat_clips([body] + ([tag] if tag else []) + [end_clip], final)
    dur = round(media.ffprobe_duration(final), 1)
    await db.stories.update_one({"_id": sid}, {"$set": {"media.duration_sec": dur, "media.tagline": bool(tag),
                                                      "media.outro_channel": ch.get("name")}})
    print(f"{sid}: {round(d, 1)}s → {dur}s, channel '{ch.get('name')}', tagline {'yes' if tag else 'NO'}", flush=True)


async def main():
    for sid in sys.argv[1:]:
        await finish(sid)

asyncio.run(main())
