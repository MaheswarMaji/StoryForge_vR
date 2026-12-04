"""Review-only condensed editions. Scene numbers in the edit list are one-based."""
import asyncio
import itertools
import json
import logging
import subprocess
from pathlib import Path

from services.full_story_short import MAX_SPEED, TARGET, probe

MAX_OMISSIONS = 3


def edit_options(chunks, timeline, seconds):
    """Enumerate cuts that fit before asking the editor which joins make narrative sense."""
    from services.shorts_cut import SENTENCE_END

    optional = []
    for pos, row in enumerate(timeline[2:-2], 2):
        i = row["i"]
        chunk = chunks[i]
        if chunk.get("beat") != "story" or chunk.get("source_quote") or chunk.get("verse"):
            continue
        previous = chunks[timeline[pos - 1]["i"]]
        if not all(SENTENCE_END.search(str(c.get("voiceover") or "").strip()) for c in (previous, chunk)):
            continue
        optional.append({"scene": i + 1, "start": row["start"], "end": timeline[pos + 1]["start"]})

    need = seconds - TARGET * MAX_SPEED
    groups = {}
    for row in timeline:
        group = chunks[row["i"]].get("group")
        if group is not None:
            groups.setdefault(group, set()).add(row["i"] + 1)

    options = []
    for n in range(1, MAX_OMISSIONS + 1):
        for cuts in itertools.combinations(optional, n):
            saved = sum(c["end"] - c["start"] for c in cuts)
            if saved < need:
                continue
            ids = {c["scene"] for c in cuts}
            if any(ids & members and not members <= ids for members in groups.values()):
                continue
            options.append(cuts)
    return sorted(options, key=lambda cuts: (len(cuts), sum(c["end"] - c["start"] for c in cuts)))


def read_timeline(story, root, seconds, transition):
    from services import media, shorts_cut
    from services.limits import render_chunks
    sid = story["_id"]
    final = root / "final" / f"{sid}.mp4"
    durations = {}
    for i, chunk in enumerate(render_chunks(story)):
        if chunk.get("excluded"):
            continue
        path = root / "clips" / sid / f"{i:02d}.mp4"
        if not path.is_file() or path.stat().st_mtime > final.stat().st_mtime + 1:
            return []
        durations[i] = media.ffprobe_duration(path)
        if durations[i] <= 0:
            return []
    timeline = shorts_cut.timeline(story, durations, transition)
    outro = (story.get("media") or {}).get("outro_sec", 3.2)
    if not timeline or abs(timeline[-1]["end"] + outro - seconds) > 0.75:
        return []
    return timeline


def editorial_choices(options, narration):
    """Keep the local editor's context for narration. Prefer lines whose content also appears in retained scenes."""
    if len(options) <= 24:
        return options
    words = {row["scene"]: set(row["line"].casefold().split()) for row in narration}
    similarities = {
        i: {j: len(a & b) / max(1, len(a | b)) for j, b in words.items() if i != j}
        for i, a in words.items()
    }

    def rank(cuts):
        skipped = {c["scene"] for c in cuts}
        overlap = min(max((score for j, score in similarities[i].items() if j not in skipped), default=0)
                      for i in skipped)
        return -overlap, len(cuts), sum(c["end"] - c["start"] for c in cuts)

    return sorted(options, key=rank)[:24]


async def plan(story, channel, root, seconds, closing_saved=0.0):
    import pipeline
    from services import llm, render_opts
    timeline = await asyncio.to_thread(read_timeline, story, root, seconds,
                                       pipeline._transition(render_opts.resolve(story, channel)))
    chunks = story["script"]["chunks"]
    options = edit_options(chunks, timeline, seconds - closing_saved)
    if not options:
        return []
    narration = [{"scene": r["i"] + 1, "line": chunks[r["i"]]["voiceover"]} for r in timeline]
    # A directly repeated sentence in consecutive story shots needs no language-model judgment.
    # Keep its first occurrence and never bypass the timing, grouped-shot or protected-beat checks.
    repeated = {after["scene"] for before, after in zip(narration, narration[1:])
                if before["line"].split() == after["line"].split() and before["line"].strip()}
    for option in options:
        if all(cut["scene"] in repeated for cut in option):
            return [{**cut, "line": chunks[cut["scene"] - 1]["voiceover"]} for cut in option]
    if not llm.ollama_url():
        return []
    options = editorial_choices(options, narration)
    choices = [[cut["scene"] for cut in option] for option in options]
    system = ("You edit Hindi devotional stories for continuity. Read the complete narration. Select a single "
              "allowed set of scenes ONLY if they are genuinely dispensable repetition, atmosphere or secondary detail. "
              "Mentally read the retained narration and check every new join. Preserve all introductions, causes, "
              "questions and answers, scripture quotations, actions needed later, resolution and teaching. "
              "Do not remove a scene if it leaves a pronoun, event or idea unexplained. When unsure return an empty list. "
              'Return JSON {"omit":[scene numbers]} only.')
    try:
        prompt = json.dumps({"narration": narration, "allowed_sets": choices}, ensure_ascii=False)
        result = await asyncio.wait_for(
            llm.ask_json(system, prompt, session="short-continuity", retries=0, fast=True), timeout=120)
    except (ValueError, RuntimeError, TimeoutError) as exc:
        logging.getLogger(__name__).warning("No condensed edit for %s: %s", story["_id"], exc)
        return []
    selected = result.get("omit") if isinstance(result, dict) else None
    if not isinstance(selected, list) or not all(type(i) is int for i in selected):
        return []
    selected = sorted(selected)
    if selected not in choices:
        return []
    return [{**cut, "line": chunks[cut["scene"] - 1]["voiceover"]} for cut in options[choices.index(selected)]]


def splice(source: Path, output: Path, seconds, cuts, ending=None):
    """Read retained scenes from the master; optionally append its subscribe image with silent audio."""
    intervals = []
    start = 0.0
    for cut in cuts:
        if cut["start"] < start or not cut["start"] < cut["end"] < seconds:
            raise ValueError("Invalid scene edit list")
        if cut["start"] > start:
            intervals.append((start, cut["start"]))
        start = cut["end"]
    story_end = ending["start"] if ending else seconds
    if start >= story_end:
        raise ValueError("Story cut overlaps the closing")
    intervals.append((start, story_end))
    cmd = ["nice", "-n", "10", "ffmpeg", "-v", "error", "-nostdin", "-y"]
    filters, streams = [], []
    for n, (a, b) in enumerate(intervals):
        cmd.extend(["-threads", "1", "-hwaccel", "none", "-ss", str(a), "-t", f"{b-a:.6f}", "-i", str(source)])
        filters.extend([f"[{n}:v]setpts=PTS-STARTPTS[v{n}]", f"[{n}:a]asetpts=PTS-STARTPTS[a{n}]"])
        streams.append(f"[v{n}][a{n}]")
    if ending:
        n = len(intervals)
        duration = ending["card_seconds"]
        # Decode a single frame in the fully visible part of the watermarked end card.
        cmd.extend(["-threads", "1", "-hwaccel", "none", "-ss", str(ending["end"] + duration / 2),
                    "-i", str(source)])
        filters.extend([f"[{n}:v]loop=loop=-1:size=1:start=0,setpts=N/(FRAME_RATE*TB),"
                        f"trim=duration={duration}[v{n}]",
                        f"[{n}:a]volume=0,asetpts=PTS-STARTPTS,apad,atrim=duration={duration}[a{n}]"])
        streams.append(f"[v{n}][a{n}]")
    filters.append("".join(streams) + f"concat=n={len(streams)}:v=1:a=1[v][a]")
    subprocess.run(cmd + ["-filter_complex_threads", "2", "-filter_complex", ";".join(filters),
                          "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-threads", "3", "-preset", "veryfast",
                          "-crf", "17", "-c:a", "aac", "-b:a", "192k", str(output)], check=True, timeout=1800)
    measured, video, audio = probe(output)
    expected = sum(b - a for a, b in intervals) + (ending["card_seconds"] if ending else 0)
    if any(abs(length - expected) > 0.2 for length in (measured, float(video["duration"]), float(audio["duration"]))):
        raise ValueError("Condensed master duration differs from the edit list")
