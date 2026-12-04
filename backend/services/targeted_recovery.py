"""Resume an owner's cut from existing stills. All work is owned by one segment_fix job."""
import hashlib
from pathlib import Path

import httpx

from db import db
from job_queue import JobCancelled, is_cancelled
from services import gemini_text, studio_repair, vision_qc
from tools import paid_repair


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


async def verify(story, item, candidate, ctx, setp):
    import pipeline
    index = item["index"]
    chunk = ctx["chunks"][index]
    qc = await vision_qc.frame_check(story, chunk, candidate)
    stage = await pipeline._stage_gate(ctx, index, chunk, candidate, lambda msg: setp(None, msg), [], repair=False)
    problems = list(qc.get("issues") or []) + [p["why"] for p in stage.get("problems", [])]
    if problems:
        return problems
    prompt = ("Review this proposed correction to scene " + str(index + 1) + ". " + item["criteria"]
              + " Report clearly visible defects only. Reply with JSON containing boolean ok and a short reason.")
    try:
        verdict = await gemini_text._json_call_once("visual_qc", "Inspect the actual artwork.", prompt, 0,
                                                   [paid_repair._part(candidate, 1280)])
    except (RuntimeError, httpx.HTTPError):
        schema = {"type": "object", "required": ["ok", "reason"], "properties": {
            "ok": {"type": "boolean"}, "reason": {"type": "string"}}}
        verdict = await vision_qc._ask([candidate], "Inspect the actual artwork.", prompt, schema)
    if isinstance(verdict, dict) and verdict.get("ok") is True:
        return []
    return [str((verdict or {}).get("reason") or "No verifying verdict")]


async def run(job, setp):
    import pipeline
    sid, jid = job["ref_id"], job["_id"]
    plan = job["payload"]["targeted_recovery"]
    story = await pipeline._load_story(sid)
    if story.get("status") in ("approved", "published", "rejected") or not story.get("hold"):
        await setp(None, "Owner decision superseded recovery")
        return
    if not story["media"].get("final_stale") and story["media"].get("final") != plan["final"]:
        if not (job.get("recovery") or {}).get("compiling"):
            raise RuntimeError("Current cut changed before recovery")
    ctx = await pipeline._segment_ctx(story, await pipeline._load_channel(story), story["script"]["chunks"])
    steps = (job.get("recovery") or {}).get("steps") or {}
    problems = {}
    for pos, item in enumerate(plan["items"]):
        if is_cancelled(jid):
            raise JobCancelled()
        index = item["index"]
        step = steps.get(str(index)) or {}
        key = f"recovery.steps.{index}"
        frame = pipeline.MEDIA_ROOT / "frames" / sid / f"{index:02d}.png"
        clip = pipeline.MEDIA_ROOT / "clips" / sid / f"{index:02d}.mp4"
        if step.get("complete") and clip.is_file() and digest(clip) == step["clip_sha"] and digest(frame) == step["frame_sha"]:
            continue
        await setp(int(90 * pos / len(plan["items"])), f"Checking existing artwork · scene {index + 1}")
        if step.get("issues"):
            problems[str(index + 1)] = step["issues"]
            continue
        original = Path(item["original"])
        if digest(original) != item["original_sha"]:
            raise RuntimeError(f"Original image changed for scene {index + 1}")
        candidate = Path(step["candidate"]) if step.get("candidate") else None
        if candidate:
            if digest(candidate) != step["candidate_sha"]:
                raise RuntimeError(f"Verified candidate changed for scene {index + 1}")
        else:
            candidate = Path(item["candidate"]) if item.get("candidate") else None
            issues = await verify(story, item, candidate, ctx, setp) if candidate else []
            if not candidate or issues:
                # Use the existing scene as the input to local edits. Never invoke whole-scene generation.
                candidate = original
                refs = [Path(story["library_refs"][cid]) for cid in item.get("refs", [])]
                for k, box in enumerate(item.get("boxes") or [None]):
                    candidate = await studio_repair.edit(sid, index, candidate,
                        item["instruction"] + (" Additional corrections: " + " ".join(issues) if issues else ""),
                        seed=item["seed"] + k, box=box, portraits=refs, note=lambda msg: setp(None, msg))
                issues = await verify(story, item, candidate, ctx, setp)
            if issues:
                problems[str(index + 1)] = issues
                await db.jobs.update_one({"_id": jid}, {"$set": {key + ".issues": issues}})
                continue
            await db.jobs.update_one({"_id": jid}, {"$set": {key + ".candidate": str(candidate),
                                                            key + ".candidate_sha": digest(candidate)}})
        if digest(frame) not in {item["working_sha"], digest(candidate)}:
            raise RuntimeError(f"Working still changed for scene {index + 1}")
        await pipeline.regenerate_segment(sid, index, setp, kind="edit", gate=False, assemble=False,
            recovery_take=item["take"], payload={"op": "apply", "still": str(candidate), "local_animation": True})
        if pipeline.media.ffprobe_duration(clip) <= 0 or digest(frame) != digest(candidate):
            raise RuntimeError(f"Scene {index + 1} integration could not be verified")
        await db.jobs.update_one({"_id": jid}, {"$set": {key + ".complete": True, key + ".frame_sha": digest(frame),
                                                        key + ".clip_sha": digest(clip)}})
    if problems:
        await db.stories.update_one({"_id": sid}, {"$set": {"status": "needs_rework", "error": "",
            "stage": "Targeted recovery needs review · scenes " + ", ".join(problems),
            "media.targeted_recovery_issues": problems}})
        return
    latest = await pipeline._load_story(sid)
    if latest["media"].get("final_stale") or latest["media"].get("final") == plan["final"]:
        await db.jobs.update_one({"_id": jid}, {"$set": {"recovery.compiling": True}})
        report = await pipeline.recompile(sid, setp, audit_now=True)
    else:
        report = await pipeline.quality_gate(sid, run_gemini=True, allow_repair=False, audit_progress=setp)
    passed = bool(report.get("ok") and report.get("gemini_audit_status") == "reviewed")
    await db.stories.update_one({"_id": sid}, {"$set": {"hold": not passed, "error": ""}})
    await db.jobs.update_one({"_id": jid}, {"$set": {"recovery.audit": report.get("gemini_audit_status"),
                                                    "recovery.passed": passed}})
