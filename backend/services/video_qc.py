"""Final video quality gate (owner request 2026-10-21: "create the checks in-build so the app runs independently and
produces quality videos consistently").

Runs at the end of every render on the FINISHED video and its scenes; objective checks only (streams, ffmpeg detectors,
the per-scene QC records the pipeline wrote, the script gates). Blocking failures keep the video out of review
(status needs_rework, with reasons); pipeline.auto_repair re-generates failing scenes once before that. The report is
stored as story.media.quality and feeds the health component "video_quality" and the morning digest.
"""
import asyncio
import json
import os
import re
import subprocess
from pathlib import Path

from services.ocr import MEDIA_ROOT

FP = "ffprobe"
FF = "ffmpeg"


def _streams(path: Path) -> dict:
    out = subprocess.run([FP, "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", str(path)],
                         capture_output=True, text=True, timeout=60, check=True).stdout
    return {s["codec_type"]: float(s.get("duration") or 0) for s in json.loads(out or "{}").get("streams", [])}


def _detect(path: Path, vf: str = "", af: str = "") -> str:
    args = [FF, "-hide_banner", "-nostats", "-i", str(path)] + (["-vf", vf] if vf else ["-vn"]) + (["-af", af] if af else ["-an"]) + ["-f", "null", "-"]
    return subprocess.run(args, capture_output=True, text=True, timeout=900, check=True).stderr


def _spans(log: str, start_key: str, end_key: str) -> list:
    starts = [float(x) for x in re.findall(rf"{start_key}:\s*([\d.]+)", log)]
    ends = [float(x) for x in re.findall(rf"{end_key}:\s*([\d.]+)", log)]
    return list(zip(starts, ends))


def _check(name, ok, detail, blocking=True):
    return {"name": name, "ok": bool(ok), "detail": str(detail)[:300], "blocking": blocking}


def analyse(story: dict) -> dict:
    """All checks for a rendered story (sync; call via asyncio.to_thread)."""
    sid = story["_id"]
    m = story.get("media") or {}
    final = MEDIA_ROOT / "final" / f"{sid}.mp4"
    chunks = (story.get("script") or {}).get("chunks") or []
    mode = story.get("mode") or "slide"
    included = {i for i, c in enumerate(chunks) if not c.get("excluded")}
    checks = []
    if not final.exists():
        return {"ok": False, "checks": [_check("final_video", False, "no final video file")], "score": 0, "blocking": ["final_video"], "repair": {"rebuild": True}, "failed_scenes": []}
    checks.append(_check("included_scenes", bool(included), "at least one scene must be included"))
    st = _streams(final)
    dur = max(st.get("video", 0), st.get("audio", 0))
    checks.append(_check("streams_aligned", st.get("video", 0) > 0 and st.get("audio", 0) > 0 and abs(st.get("video", 0) - st.get("audio", 0)) < 0.6,
                         f"video {st.get('video', 0):.1f}s / audio {st.get('audio', 0):.1f}s"))
    # every scene clip: its picture covers its narration (the 2026-10-20 "freeze" bug)
    clips = sorted((MEDIA_ROOT / "clips" / sid).glob("[0-9][0-9].mp4"))
    clips = [p for p in clips if int(p.stem) in included]
    short = [p.stem for p in clips if (lambda d: d.get("video", 0) < d.get("audio", 0) - 0.6)(_streams(p))]
    # a clip whose narration is missing (Pramati scene 13, 2026-11-13: the clip's audio track silent for all 8.8 s, a
    # 3.8 s hole in the final) — re-voiced onto the same picture by the repair
    mute = []
    for p in clips:
        cd = max(_streams(p).values() or [0])
        spans = _spans(_detect(p, af="silencedetect=n=-45dB:d=1.5"), "silence_start", "silence_end")
        # silent from the first moment and for most of the clip — a short line ending early (Satrujit's 6 s scenes
        # with 2 s of narration) still starts with the voice
        if cd and spans and spans[0][0] < 0.3 and sum(b - a for a, b in spans) > 0.6 * cd:
            mute.append(int(p.stem))
    checks.append(_check("scene_clips", len(clips) == len(included) and not short,
                         f"{len(clips)}/{len(included)} included clips" + (f", picture shorter than narration in {short}" if short else "")))
    # frozen picture: freezes longer than 3 s inside the narrated part (end card excluded)
    # the designed ending (spoken tagline card + end card) is a still picture with little sound — not a defect
    body = max(0.0, dur - float(m.get("outro_sec") or 4.0) - 0.3)
    fr = [(a, b) for a, b in _spans(_detect(final, vf="freezedetect=n=0.003:d=3"), "freeze_start", "freeze_end") if a < body]
    frozen = sum(min(b, body) - a for a, b in fr)
    checks.append(_check("no_frozen_picture", frozen <= 0.15 * body and not any(b - a > 6 for a, b in fr),
                         f"{len(fr)} freeze(s) ≥3 s, {frozen:.1f}s total of {body:.0f}s" if fr else "none"))
    # the fade into the designed ending is not a defect: Arjuna's 381.4-382.0 s ran 0.4 s past the body (2026-10-28);
    # a longer black gap before the ending still fails
    bl = [(a, b) for a, b in _spans(_detect(final, vf="blackdetect=d=0.5:pix_th=0.08"), "black_start", "black_end")
          if 0.4 < a < body and not (b >= body and b - a <= 1.5)]
    checks.append(_check("no_black_frames", not bl, f"{len(bl)} black span(s): {bl[:3]}" if bl else "none"))
    sil = [(a, b) for a, b in _spans(_detect(final, af="silencedetect=n=-45dB:d=2.5"), "silence_start", "silence_end") if a < body]
    checks.append(_check("no_long_silence", not sil, f"{len(sil)} silence(s) ≥2.5 s: {[(round(a, 1), round(b, 1)) for a, b in sil[:3]]}" if sil else "none"))
    lufs = re.findall(r"I:\s*(-?[\d.]+) LUFS", _detect(final, af="ebur128"))
    lv = float(lufs[-1]) if lufs else None
    checks.append(_check("loudness", lv is not None and -20 <= lv <= -11, f"{lv} LUFS (target ≈ -14…-16)", blocking=False))
    target = float(story.get("target_seconds") or 0)
    checks.append(_check("duration", not target or 0.6 * target <= dur <= 1.5 * target, f"{dur:.0f}s for a {target:.0f}s target"))
    # blocking since 2026-10-22: Nahusha passed at 92 s for a 420 s target
    # per-scene QC the pipeline recorded
    fq = {k: v for k, v in (m.get("frame_qc") or {}).items() if k.isdigit() and int(k) in included}
    crep = m.get("clip_report") or {}

    def _fell_back_clean(k, v):
        # the AI clip broke identity (a figure added, a head changed) and the scene fell back to its APPROVED still
        # with a camera move — the final video shows the still, which passed. Counting it as a failure blocked
        # Garuda for 4 good scenes (2026-10-25).
        issues = [str(x) for x in v.get("issues") or []]
        return (v.get("clip_issues") and issues and all(x.startswith("animated frames") for x in issues)
                and (crep.get(k) or {}).get("status") not in (None, "animated"))
    fallback_ok = sorted(int(k) + 1 for k, v in fq.items() if not v.get("ok", True) and _fell_back_clean(k, v))
    bad = sorted(int(k) + 1 for k, v in fq.items() if not v.get("ok", True) and not _fell_back_clean(k, v))
    skipped = sorted({int(k) + 1 for k, v in fq.items() if v.get("skipped")} | {i + 1 for i in included if str(i) not in fq})
    if mode != "stock":
        checks.append(_check("character_qc", not bad, f"failed scenes {bad}" if bad else f"{len(fq)} scenes passed"
                             + (f" (scenes {fallback_ok} use their approved still: the clip changed a character)"
                                if fallback_ok else "")))
        checks.append(_check("character_qc_ran", not skipped, f"QC skipped on scenes {skipped}" if skipped else "ran on every scene"))
    vq = {k: v for k, v in (m.get("voice_qc") or {}).items() if k.isdigit() and int(k) in included}
    from services import voice_qc as _vqc
    chunks_ = (story.get("script") or {}).get("chunks") or []

    def _spelling_only(k, v):  # stored verdicts predate the spelling-tolerant second opinion (services/voice_qc)
        i = int(k)
        return bool(v.get("heard")) and i < len(chunks_) and \
            _vqc.skeleton_ratio(str(chunks_[i].get("voiceover") or ""), v["heard"]) >= _vqc.SKELETON_MIN
    vbad = sorted(int(k) + 1 for k, v in vq.items() if not v.get("ok", True) and not _spelling_only(k, v))
    checks.append(_check("narration_in_clips", not mute, f"scenes {[i + 1 for i in mute]} have no narration in their clip"
                         if mute else "every clip carries its narration"))
    vskip = sorted(int(k) + 1 for k, v in vq.items() if v.get("skipped"))
    checks.append(_check("narration_qc", not vbad, f"unintelligible narration in scenes {vbad}" if vbad
                         else (f"{len(vq) - len(vskip)} scenes intelligible" if vq else "not recorded")))
    vbad = sorted(set(vbad) | {i + 1 for i in mute})  # re-voiced by the repair (after the narration_qc verdict)
    vskip = sorted(set(vskip) | {i + 1 for i in included if chunks[i].get("voiceover") and str(i) not in vq})
    vbad = sorted(set(vbad) | set(vskip))
    if vq or vskip:  # missing and skipped checks require verification
        checks.append(_check("narration_qc_ran", not vskip, f"narration QC skipped on scenes {vskip}" if vskip else "ran on every scene"))
    # one narrator engine per video (2026-10-26: Edge was unreachable for one scene of Yayati and the router fell back to
    # Kokoro — a different voice mid-video). Edge alone writes a <scene>.mp3.words.json; when the video used Edge, a scene
    # without it was voiced by a fallback and is re-voiced by the automatic repair
    aud = MEDIA_ROOT / "audio" / sid
    voiced = [i for i in included if (aud / f"{i:02d}.mp3").exists()]
    asked = any(str(c.get("voice") or "").startswith("edge:") for c in chunks_)  # the script names Edge voices
    if (m.get("voice_cast") or {}).get("narrator"):
        # cast voices (services/voice_cast): every scene must carry the voices the cast gave it — the narrator never
        # changes inside a video
        cast = m["voice_cast"]
        used = m.get("voice_used") or {}
        wrong = [i + 1 for i in voiced if str(i) in used and cast["narrator"] not in used[str(i)]
                 and not set(used[str(i)]) <= set((cast.get("characters") or {}).values())]
        checks.append(_check("voice_engine", not wrong, f"scenes {wrong} not voiced by the video's narrator "
                             f"{cast['narrator']}" if wrong else f"one narrator throughout ({cast['narrator']})"))
        vbad = sorted(set(vbad) | set(wrong))
    elif m.get("narrator") == "local":
        # the video was narrated locally as a whole (Edge unreachable when it started, 2026-11-07): one engine means no
        # scene carries Edge narration; such a scene is re-voiced locally by the repair (Kokoro clears words.json)
        edge_scenes = [i + 1 for i in voiced if (aud / f"{i:02d}.mp3.words.json").exists()]
        checks.append(_check("voice_engine", not edge_scenes, f"scenes {edge_scenes} still carry Edge narration in a "
                             "locally narrated video" if edge_scenes else "one voice engine throughout (local)"))
        vbad = sorted(set(vbad) | set(edge_scenes))
    elif asked or any((aud / f"{i:02d}.mp3.words.json").exists() for i in voiced):  # …or the video used Edge
        mixed = [i + 1 for i in voiced if not (aud / f"{i:02d}.mp3.words.json").exists()
                 and (not asked or str(chunks_[i].get("voice") or "").startswith("edge:") or not chunks_[i].get("voice"))]
        checks.append(_check("voice_engine", not mixed, f"scenes {mixed} voiced by a fallback engine, not the video's Edge "
                             "voice" if mixed else "one voice engine throughout"))
        vbad = sorted(set(vbad) | set(mixed))
    fb = []
    if mode == "clip":
        rep = {k: v for k, v in (m.get("clip_report") or {}).items() if k.isdigit() and int(k) in included}
        fb = [int(k) + 1 for k, v in rep.items() if v.get("status") != "animated"]
        # a scene whose clip failed QC shows its approved still with a camera move — acceptable for a few scenes;
        # blocking only when most clips failed (the clip engine itself is broken). Was ≤25 % (Garuda 4/15 blocked).
        checks.append(_check("clips_animated", len(fb) <= max(1, len(rep) // 2), f"{len(rep) - len(fb)}/{len(rep)} animated"
                             + (f", approved stills with camera motion in scenes {sorted(fb)}" if fb else "")))
    try:
        import tasks
        active = sorted(included)
        script = {**(story.get("script") or {}), "chunks": [chunks[i] for i in active]}
        q = tasks._script_quality_issues(script, int(target or 90))
        for key in ("fragments", "offensive_terms", "sermon_padding"):
            if key in q:
                q[key] = [active[i] for i in q[key] if isinstance(i, int) and 0 <= i < len(active)]
        if "duplicate_voiceovers" in q:
            q["duplicate_voiceovers"] = [(active[a], active[b], *rest) for a, b, *rest in q["duplicate_voiceovers"]]
    except Exception as exc:
        q = {}
        checks.append(_check("script_check_error", False, str(exc)))
    if "offensive_terms" in q:
        checks.append(_check("respectful_language", False, f"slur/derogatory term in scenes {[i + 1 for i in q['offensive_terms']]}"))
    if "sermon_padding" in q:
        checks.append(_check("no_sermon_padding", False, f"{len(q['sermon_padding'])} preaching scenes instead of story"))
    if "fragments" in q:
        checks.append(_check("no_fragments", False, f"unfinished sentences in scenes {[i + 1 for i in q['fragments']][:8]}"))
    if "duplicate_voiceovers" in q:  # repeated narration is never ready to post (Muchukunda told its ending twice)
        checks.append(_check("no_repeated_narration", False,
                             f"scenes {[ (a + 1, b + 1) for a, b, *_ in q['duplicate_voiceovers']][:8]} repeat the same line"))
    checks.append(_check("script_quality", not q,
                         ", ".join(sorted(q)) or "clean", blocking=False))
    # rough cut (advisory): a fast hook, no scene dragging, the editor's viral estimate
    if clips:
        lens = [max(_streams(p).values() or [0]) for p in clips]
        slow = [i + 1 for i, d in enumerate(lens) if d > 15]
        checks.append(_check("pacing", lens[0] <= 10 and not slow,
                             f"hook {lens[0]:.1f}s" + (f"; scenes over 15 s: {slow}" if slow else "; no scene over 15 s"), blocking=False))
    vs = ((story.get("script") or {}).get("viral_score") or {}).get("total")
    if isinstance(vs, (int, float)):
        vmin = int(os.environ.get("VIRAL_MIN", "85"))  # owner 2026-10-22: ≥85 to be ready to post
        vsd = (story.get("script") or {}).get("viral_score") or {}
        if vsd.get("critic_ok") is False:  # the critic's reply was not usable: report, do not block on a non-score
            checks.append(_check("viral_score", True, f"{vs}/100 (critic unavailable — measured parts only)", blocking=False))
        else:
            # owner 2026-10-25: "try to reach 85 but do not set 85 as a rigid limit" — 85 is the target the tuning rounds
            # aim for; only a clearly weak script (below VIRAL_FLOOR, where the score's own defect caps sit) blocks
            floor = int(os.environ.get("VIRAL_FLOOR", "60"))
            if vs >= vmin:
                checks.append(_check("viral_score", True, f"{vs}/100 (virality {vsd.get('version', '')}, target {vmin} reached)"))
            elif vs >= floor:
                checks.append(_check("viral_score", False, f"{vs}/100 — below the {vmin} target, above the {floor} floor",
                                     blocking=False))
            elif (story.get("script") or {}).get("imported_verbatim"):
                # an owner-supplied, locked script is never rewritten automatically, so blocking it only throws away
                # the render: the score goes to the owner's review instead (2026-10-26, Yayati)
                checks.append(_check("viral_score", False, f"{vs}/100 — below the {floor} floor; owner-supplied script, "
                                     f"for review", blocking=False))
            else:
                checks.append(_check("viral_score", False, f"{vs}/100 — below the {floor} floor (target {vmin})"))
    if (story.get("script") or {}).get("history"):  # Ages of India: the script was checked against its facts sheet
        sp = story.get("script_problems") or {}
        checks.append(_check("fact_check", not sp, "every scene matches its cited facts" if not sp
                             else f"script problems in {len(sp)} scene(s): {str(next(iter(sp.values())))[:160]}"))
    ed = (story.get("script") or {}).get("editor") or {}
    if "factual_ok" in ed:
        checks.append(_check("fact_check", ed.get("factual_ok") is not False,
                             "editor confirms the facts" if ed.get("factual_ok") is not False
                             else f"editor still flags facts after {'two passes' if ed.get('second_pass') else 'one pass'}"))
        # blocking since 2026-10-22: a mythology video with a known factual error is not ready to post
    blocking = [c for c in checks if c["blocking"] and not c["ok"]]
    score = round(100 * sum(c["ok"] for c in checks) / max(1, len(checks)))
    short_i = [int(x) for x in short]
    # scenes with no clip at all are re-made too (2026-10-27: an edit deleted 7 Yayati scenes; the repair re-made only
    # the one QC had flagged and the video stayed 38/45). Scenes the owner excluded from the video are left out.
    short_i += [i for i, c in enumerate(chunks) if not (isinstance(c, dict) and c.get("excluded"))
                and not (MEDIA_ROOT / "clips" / sid / f"{i:02d}.mp4").exists()]
    return {"ok": not blocking, "score": score, "checks": checks, "blocking": [c["name"] for c in blocking],
            "failed_scenes": sorted(set(bad + vbad)),
            # what an automatic repair would re-make (0-based scene indices)
            "repair": {"visual": sorted({b - 1 for b in bad} | set(short_i)), "voice": sorted({b - 1 for b in vbad} - {b - 1 for b in bad}),
                       "recheck": sorted(b - 1 for b in skipped),
                       # 2026-11-12: every blocking check gets a repair — unfinished narration is completed and re-voiced
                       # (picture kept); clips that did not animate are animated again when too few animated
                       "text": sorted(i for i in (q.get("fragments") or []) if isinstance(i, int)),
                       "motion": sorted({b - 1 for b in fb} - {b - 1 for b in bad} - set(short_i))
                       if "clips_animated" in [c["name"] for c in blocking] else []}}


async def run(story: dict) -> dict:
    return await asyncio.to_thread(analyse, story)
