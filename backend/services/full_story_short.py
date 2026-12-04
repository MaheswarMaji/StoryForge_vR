"""CPU-only, whole-story portrait edition of a finished GD mythology master."""
import json
import math
import os
import subprocess
import tempfile
from pathlib import Path

CHANNEL_ID = "6ab539e498207a98c150ac2e"
EDITION_VERSION = 3
MAX_SPEED = 1.5
VIDEO_LIMIT = 600
SHORT_LIMIT = 180
TARGET = 179


def probe(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        check=True, capture_output=True, text=True, timeout=60,
    )
    info = json.loads(result.stdout)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
    return float(info["format"]["duration"]), video, audio


def release_kind(seconds):
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Invalid master duration")
    if seconds > VIDEO_LIMIT:
        return "over_limit"
    return "short" if seconds <= MAX_SPEED * SHORT_LIMIT else "video"


def framing_ranges(source):
    from services import face_id
    script = Path(__file__).resolve().parents[1] / "tools" / "short_framing.py"
    model = Path(face_id.MODELS) / "models" / "buffalo_l" / "det_10g.onnx"
    result = subprocess.run(["nice", "-n", "10", face_id.PYTHON, "-B", str(script), str(source), str(model)],
                            check=True, capture_output=True, text=True, timeout=1800,
                            env={**os.environ, "CUDA_VISIBLE_DEVICES": "", "OPENBLAS_NUM_THREADS": "1"})
    return json.loads(result.stdout.splitlines()[-1])


def framing_graph(ranges, speed, width):
    # The channel's highlight layout uses a 1240-wide window on a 1920-wide master.
    ratio = 1240 / 1920
    wide = []
    offsets = []
    for i, shot in enumerate(ranges):
        left, right = shot["left"], shot["right"]
        start = shot["start"]
        end = ranges[i + 1]["start"] if i + 1 < len(ranges) else None
        active = f"gte(t,{start})" if end is None else f"(gte(t,{start})*lt(t,{end}))"
        # Keep the central caption area inside a shifted window too.
        lo, hi = min(left, 0.23), max(right, 0.77)
        if left >= right or hi - lo > ratio:
            wide.append(active)
            continue
        origin = min(lo, max(hi - ratio, (1 - ratio) / 2))
        offset = round((origin - (1 - ratio) / 2) * width)
        if offset:
            offsets.append(f"{offset}*{active}")
    full = "+".join(wide) or "0"
    x = "+".join(["(iw-ow)/2", *offsets])
    return (
        "[0:v:0]setpts=PTS-STARTPTS,split=3[bg][big][all];"
        "[bg]scale=180:320:force_original_aspect_ratio=increase,crop=180:320,boxblur=5:2,"
        "eq=brightness=-0.22:saturation=0.9,scale=1080:1920,setsar=1[back];"
        f"[big]crop=w=trunc(iw*{ratio}/2)*2:h=ih:x='{x}':y=0,scale=1080:940,setsar=1[b];"
        "[all]scale=1080:608,setsar=1[f];"
        f"[back][b]overlay=0:520:enable='not({full})'[scene];"
        f"[scene][f]overlay=0:686:enable='{full}',setpts=PTS/{speed},fps=25,format=yuv420p[v];"
        f"[0:a:0]asetpts=PTS-STARTPTS,atempo={speed}[a]"
    )


class DurationLimit(ValueError):
    """The complete encode exceeds 180 seconds even at the maximum speed."""


def render(source: Path, output: Path, *, end_card_seconds=0.0):
    seconds, video, audio = probe(source)
    if release_kind(seconds) != "short":
        raise ValueError("Only masters up to 4:30 qualify for a full-story Short")
    if video["width"] * 9 != video["height"] * 16 or video.get("sample_aspect_ratio", "1:1") not in ("1:1", "N/A"):
        raise ValueError("Expected a 16:9 master with square pixels")
    # A tiny encoding overrun at the 3-minute boundary is handled by a second pass.
    speed = 1 if seconds <= SHORT_LIMIT else min(MAX_SPEED, seconds / TARGET)
    ranges = framing_ranges(source)
    if end_card_seconds:
        # The subscribe artwork must fit in full even when its preceding shot was a close-up.
        card_start = max(0.0, seconds - end_card_seconds)
        ranges = [shot for shot in ranges if shot["start"] < card_start]
        ranges.append({"start": card_start, "left": 1, "right": 0})
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        tmp = Path(folder) / "edition.mp4"
        for _ in range(2):
            graph = framing_graph(ranges, speed, video["width"])
            subprocess.run([
                "nice", "-n", "10", "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-hwaccel", "none", "-threads", "2", "-i", str(source), "-filter_complex_threads", "2",
                "-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
                "-threads", "4", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", str(tmp),
            ], check=True, timeout=3600)
            duration, v, a = probe(tmp)
            if duration > SHORT_LIMIT and speed == 1:
                speed = seconds / TARGET
                continue
            if duration > SHORT_LIMIT and speed == MAX_SPEED:
                raise DurationLimit("Full story exceeds three minutes at 1.5×")
            if (duration > SHORT_LIMIT or (v["width"], v["height"]) != (1080, 1920)
                    or abs(float(v["duration"]) - float(video["duration"]) / speed) > 0.15
                    or abs(float(a["duration"]) - float(audio["duration"]) / speed) > 0.15
                    or abs(float(a["duration"]) - float(v["duration"])) > 0.2):
                raise ValueError("Full-story encode failed duration, portrait layout, or audio sync checks")
            os.replace(tmp, output)
            return {"kind": "short", "source_seconds": seconds, "duration_sec": duration, "speed": speed}
    raise RuntimeError("Could not fit the entire story within three minutes")


def applicable(story):
    media = story.get("media") or {}
    return (story.get("channel_id") == CHANNEL_ID and not story.get("teaser_of")
            and media.get("aspect") == "16:9" and bool(media.get("final")))


async def enabled():
    from db import db
    return bool(await db.settings.find_one({"key": "full_story_shorts", "enabled": True}, {"_id": 1}))


def master_verified(media):
    quality = media.get("quality") or {}
    return not media.get("final_stale") and quality.get("ok") and quality.get("final") == media.get("final")


def already_posted(story):
    accounts = [story.get("publish") or {}, *(story.get("publish_by") or {}).values()]
    return any(account.get("youtube") for account in accounts if isinstance(account, dict))


def current_edition(edition):
    return (edition.get("version") == EDITION_VERSION or
            (edition.get("version") == 2 and edition.get("kind") == "short"))


def render_edition(source, dest, seconds, cuts, ending=None):
    if not cuts and not ending:
        return render(source, dest)
    from services.short_condense import splice
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        shortened = Path(temp) / "condensed.mp4"
        splice(source, shortened, seconds, cuts, ending)
        edition = render(shortened, dest, end_card_seconds=ending["card_seconds"] if ending else 0.0)
    return {**edition, "kept_seconds": edition["source_seconds"], "source_seconds": seconds, "omitted": cuts,
            **({"subscribe_ending": ending} if ending else {})}


async def tick():
    from db import db
    from job_queue import enqueue
    if not await enabled():
        return
    query = {"channel_id": CHANNEL_ID, "status": "in_review", "media.aspect": "16:9",
             "media.quality.ok": True, "media.final_stale": {"$ne": True},
             "media.approved_edition": {"$exists": False},
             "$or": [{"media.review_edition.ending_revision": {"$ne": 1}},
                     {"$expr": {"$ne": ["$media.final", "$media.review_edition.source"]}}]}
    isolated = await db.settings.find_one({"key": "full_story_shorts", "isolated_cpu": True}, {"_id": 1})
    async for s in db.stories.find(query):
        if applicable(s) and master_verified(s["media"]) and not already_posted(s):
            if isolated:
                import asyncio
                await asyncio.to_thread(start_cpu_worker, s["_id"])
                return
            else:
                await enqueue("full_story_edition", s["_id"], "Prepare full-story release for review")


def start_cpu_worker(story_id):
    """Run the Shorts postprocessor independently of active, long-running production workers."""
    import hashlib
    import sys
    backend = Path(__file__).resolve().parents[1]
    unit = "storyforge-short-" + hashlib.sha256(story_id.encode()).hexdigest()[:24]
    result = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", f"--unit={unit}",
                             "--property=Nice=10", f"--property=WorkingDirectory={backend}",
                             "--setenv=PATH=" + os.environ["PATH"], sys.executable, "-B",
                             str(backend / "tools/prepare_short_edition.py"), story_id],
                            capture_output=True, text=True, timeout=15)
    if result.returncode and "already exists" not in result.stderr:
        raise RuntimeError(result.stderr.strip())


async def prepare(job, setp):
    import asyncio
    import uuid
    from db import db
    from services.ocr import MEDIA_ROOT
    sid = job["ref_id"]
    if not await enabled():
        return
    # The queue holds the story mutation lock throughout this handler.
    s = await db.stories.find_one({"_id": sid, "status": "in_review"})
    if not s or not applicable(s) or already_posted(s):
        return
    media = s["media"]
    source_url = media["final"]
    prepared = media.get("review_edition") or {}
    if not master_verified(media) or (prepared.get("source") == source_url and prepared.get("ending_revision") == 1):
        return
    source = MEDIA_ROOT / "final" / f"{sid}.mp4"
    seconds, _, _ = await asyncio.to_thread(probe, source)
    kind = release_kind(seconds)
    from services.short_ending import closing_edit
    ending = await asyncio.to_thread(closing_edit, source, seconds, media) if kind != "over_limit" else None
    saved = ending["end"] - ending["start"] if ending else 0.0
    if kind != "over_limit":
        kind = release_kind(seconds - saved)
    edition = {"ending_revision": 1, "version": EDITION_VERSION, "kind": kind, "source": source_url, "file": source_url, "duration_sec": seconds}
    cuts = []
    if kind == "video":
        from services import short_condense
        channel = await db.channels.find_one({"_id": s["channel_id"]}) or {}
        await setp(5, "Checking which scenes can be omitted without losing the story")
        cuts = await short_condense.plan(s, channel, MEDIA_ROOT, seconds, closing_saved=saved)
    if kind == "short" or cuts:
        await setp(10, "Fitting the whole master into a vertical frame on CPU")
        name = f"{uuid.uuid4().hex}.mp4"
        dest = MEDIA_ROOT / "full_story_shorts" / sid / name
        try:
            edition.update(await asyncio.to_thread(render_edition, source, dest, seconds, cuts, ending))
            edition["file"] = f"/api/media/full_story_shorts/{sid}/{name}"
        except DurationLimit:
            edition["kind"] = "video"
    await db.stories.update_one({"_id": sid, "status": "in_review", "media.final": source_url,
                                 "media.final_stale": {"$ne": True}, "media.quality.final": source_url,
                                 "media.quality.ok": True, "media.approved_edition": {"$exists": False}},
                                {"$set": {"media.review_edition": edition}})


async def approval_edition(story, viewed_file):
    media = story.get("media") or {}
    edition = media.get("review_edition")
    if media.get("approved_edition"):
        raise ValueError("A primary release has already been approved for this story")
    if not applicable(story) or (not edition and not await enabled()):
        return None
    if already_posted(story):
        raise ValueError("A primary release is already on YouTube")
    if (story.get("status") != "in_review" or not master_verified(media) or not edition
            or edition.get("source") != media.get("final") or not current_edition(edition)):
        raise ValueError("The verified master is waiting for release preparation")
    if edition["kind"] == "over_limit":
        raise ValueError("This master exceeds the ten-minute ceiling")
    if edition["kind"] == "short" and viewed_file == media["final"]:
        return {"kind": "video", "source": viewed_file, "file": viewed_file, "duration_sec": edition["source_seconds"]}
    if viewed_file != edition["file"]:
        raise ValueError("Refresh the story and review the current release before approval")
    return edition


def publish_asset(story, root):
    """An approved vertical edition is binding for every publishing entry point."""
    media = story["media"]
    edition = media.get("approved_edition")
    if not edition:
        if media.get("review_edition"):
            raise RuntimeError("No release version was approved")
        return root / "final" / f"{story['_id']}.mp4", media["final"], media.get("aspect", "9:16")
    if edition["source"] != media["final"] or media.get("final_stale") or edition["kind"] not in ("video", "short"):
        raise RuntimeError("Approved edition does not match the current master")
    if edition["kind"] == "short":
        folder = root / "full_story_shorts" / story["_id"]
        path = folder / Path(edition["file"]).name
        if edition["file"] != f"/api/media/full_story_shorts/{story['_id']}/{path.name}" or not path.is_file():
            raise RuntimeError("Approved full-story Short is missing")
        return path, edition["file"], "9:16"
    return root / "final" / f"{story['_id']}.mp4", edition["file"], "16:9"
