"""Final-video audit on the FREE Gemini keys only (owner 2026-11-22: "free keys can audit, images with paid keys"):
Drive links for the final video and numbered stills, with attached media and cast references.

  free_audit.py <story id>...

The paid key is excluded from the free key pool. Requests count in the shared gemini_requests ledger under
purpose "audit". A 429 is only given back, never marked "used up": the server clock is ahead, so its quota day is not
Google's and the mark would land on the wrong day. Nothing here writes to a story or its media."""
import hashlib
import asyncio
import base64
import json
import os
import sys
from io import BytesIO
from tempfile import TemporaryDirectory
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

import httpx

WORK = ROOT.parent / "storage" / "gemini_audit"
AUDIT_PROFILE = "drive-stills-and-cast-v2"


AUDIT_PROMPT = """You are the final quality auditor of a Hindi mythology video before it is uploaded to YouTube.
Title: {title}
You have the whole video (picture + sound) and the source still of every scene. A scene is either animated from its
still or is that still with a slow camera move. The JSON below gives each scene's time span, whether it is animated,
its cast and narration.

Report only defects an ordinary viewer would notice, that you can actually see or hear:
- people: the same character twice, extra/fused bodies, extra limbs, badly deformed hands or face, a wrong head
- anatomy: count each visible person's arms and hands separately in the still and during motion. Respect intentional
  occlusion. For standard four-armed Vishnu check four distinct attached hands and his chakra, conch, mace and lotus,
  one each. Human avatars use their own iconography. Say which arm/object is missing, extra, fused or incorrect.
- identity: clearly wrong gender, age or species, or a main character who looks like someone else
- life stage (check EVERY scene against the narration): is each character the age this moment of the story needs? A
  character born earlier who now rules, is crowned, marries or fights must be drawn grown up, never as the baby or
  child; a young person in a later old-age scene must be drawn old. A wrong life stage is always "critical"
- content: the picture contradicts the narration, offensive depiction of a deity, modern objects
- text: garbled lettering baked into the picture (the subtitles and the channel logo are intentional)
- motion: morphing, someone appearing or vanishing, a broken animation
- audio: missing, cut or wrong narration; edit: black, frozen-broken or repeated segments
Intentional and NOT defects: painterly style, slow zooms on stills, title and end cards, artistic licence, crowds,
many-armed or many-headed beings where the story calls for them. Never invent a defect to fill the list.

severity: "critical" (must not be published), "major" (clearly hurts quality), "minor" (most viewers would miss it).
where: "still" (visible in the source still), "motion" (still is fine, animation is broken), "audio" or "edit".
Return JSON only:
{{"verdict": "publish" | "repair", "summary": "max 50 words", "issues": [{{"scene": 1, "severity": "major",
"where": "still", "confidence": 0.9, "seen": "exactly what is wrong and where in the picture",
"fix": "for still: one precise image-edit instruction changing only that; for motion: a corrected motion description"}}]}}

SCENES:
{scenes}"""


def _still_book(path, stills):
    """One numbered source still per page, with the label in the margin."""
    from PIL import Image, ImageDraw
    pages = []
    for scene, jpeg in stills.items():
        with Image.open(BytesIO(jpeg)) as image:
            page = Image.new("RGB", (image.width, image.height + 36), "white")
            page.paste(image, (0, 36))
        ImageDraw.Draw(page).text((12, 10), f"Scene {scene}", fill="black")
        pages.append(page)
    pages[0].save(path, "PDF", save_all=True, append_images=pages[1:])


async def audit(sid, client, faults=None, signature=None, *, reference_review=False, focus="", progress=None):
    import pipeline
    from db import db
    from services import gemini, gemini_repair, gemini_text, media, render_opts

    from services.gemini_repair import LEDGER
    usage = await db.settings.find_one(LEDGER) or {}
    today = usage.get("days", {}).get(gemini._quota_day(), {})
    if today.get("audit_total", 0) >= gemini_text._cap("audit"):
        print("[free audit] daily audit allowance used; local verification continues", flush=True)
        return False
    out = WORK / sid
    out.mkdir(parents=True, exist_ok=True)
    s = await db.stories.find_one({"_id": sid})
    video = pipeline.MEDIA_ROOT / "final" / f"{sid}.mp4"
    channel = await pipeline._load_channel(s)
    chunks = s["script"]["chunks"]
    keep = [i for i, c in enumerate(chunks) if not c.get("excluded")]
    lens = [media.ffprobe_duration(pipeline.MEDIA_ROOT / "clips" / sid / f"{i:02d}.mp4") for i in keep]
    overlap = min(pipeline._transition(render_opts.resolve(s, channel)), min(lens) / 3)
    names = {c.get("id"): c.get("name") for c in s.get("characters") or []}
    report = (s.get("media") or {}).get("clip_report") or {}
    scenes, parts, stills, at = [], [], {}, 0.0
    for i, d in zip(keep, lens):
        scenes.append({"scene": i + 1, "from": round(at, 1), "to": round(at + d, 1),
                       "animated": (report.get(str(i)) or {}).get("status") == "animated",
                       "cast": [names.get(x) or x for x in chunks[i].get("cast") or []],
                       "existing_issues": (faults or {}).get(str(i), {}),
                       "narration": chunks[i].get("voiceover")})
        at += d - overlap
        frame = pipeline.MEDIA_ROOT / "frames" / sid / f"{i:02d}.png"
        if frame.is_file():
            stills[i + 1] = gemini_repair.jpeg(frame, 768)
            parts += [{"text": f"Scene {i + 1} source still:"}, {"inlineData": {"mimeType": "image/jpeg",
                      "data": base64.b64encode(stills[i + 1]).decode()}}]
    story_portraits = s.get("library_refs") or {}
    roster = [{k: c.get(k) for k in ("id", "name", "description")} for c in s.get("characters") or []]
    for scene, i in zip(scenes, keep):
        chunk = chunks[i]
        scene.update(cast_ids=chunk.get("cast"), visual=chunk.get("visual"),
                     still_direction=chunk.get("image_prompt"), motion_direction=chunk.get("video_prompt"))
    prompt = AUDIT_PROMPT.format(title=s.get("title_english"), scenes=json.dumps(scenes, ensure_ascii=False))
    prompt += ("\nAPPROVED CAST REFERENCES: " + json.dumps(roster, ensure_ascii=False) +
               "\nFor every visible named character in every scene, compare with the approved description and portrait "
               "and check consistency across scenes, even when scenes recur far apart. Check scalp hair, hairline, facial hair, tilak, age, attire, limbs "
               "and held objects. A clean-shaven face does not mean a shaved head. Treat baby and adult portrayals as "
               "distinct references and use the narration and scene description to decide which belongs. Start by checking every scene still against its cast portrait before summarizing the video. Record every "
               "affected scene separately, including repeated continuity errors. Distinguish a mismatched source still "
               "from drift that appears only during animation. Record observations independently from the earlier audit.")
    for char in roster:
        portrait = story_portraits.get(char["id"])
        if portrait and Path(portrait).is_file():
            parts.extend([{"text": f"Approved portrait of {char['name']} ({char['id']}):"},
                          {"inlineData": {"mimeType": "image/jpeg",
                           "data": base64.b64encode(gemini_repair.jpeg(Path(portrait), 768)).decode()}}])
    if focus:
        prompt += "\nPriority for this review: " + focus
    keys = gemini_repair._keys()
    cfg = gemini_repair.Config(str(s.get("owner_id") or ""), 0)
    if not stills:
        print("[free audit] no scene stills found", flush=True)
        return False
    if progress:
        await progress(None, "Uploading the full video to Drive")
    link, uploaded, dead, last = await gemini_repair.drive_link(cfg, video), {}, set(), "no free key/model left"
    if not link:
        raise RuntimeError("Drive full-video upload unavailable")
    stills_link = ""
    try:
        if progress:
            await progress(None, "Uploading the numbered scene stills to Drive")
        with TemporaryDirectory(prefix="storyforge-audit-") as folder:
            book = Path(folder) / f"{sid}-scene-stills.pdf"
            await asyncio.to_thread(_still_book, book, stills)
            stills_link = await gemini_repair.drive_link(cfg, book, "application/pdf")
        if not stills_link:
            raise RuntimeError("Drive stills upload unavailable")
        prompt += f"\nFull video on the owner's Drive: {link}\nNumbered source stills on the owner's Drive: {stills_link}"
        for model in gemini.TEXT_MODELS:
            for key in keys:
                kid = gemini_repair._kid(key)
                if key in dead or not await gemini_text._reserve("audit", kid, model):
                    continue
                try:
                    if key not in uploaded:
                        try:
                            if progress:
                                await progress(None, "Preparing the video attachment in Gemini")
                            uploaded[key] = await gemini_repair._upload_video(client, key, video)
                        except Exception:
                            dead.add(key)
                            raise
                    if progress:
                        await progress(None, "Waiting for Gemini’s video and stills review")
                    r = await client.post(f"{gemini.BASE}/models/{model}:generateContent",
                                          headers={"x-goog-api-key": key},
                                          json={"contents": [{"role": "user", "parts": [
                                                    {"fileData": {"mimeType": "video/mp4", "fileUri": uploaded[key][0]}},
                                                    *parts, {"text": prompt}]}],
                                                "generationConfig": {"responseMimeType": "application/json",
                                                                     "maxOutputTokens": 16000,
                                                                     "mediaResolution": "MEDIA_RESOLUTION_LOW"}})
                except Exception as x:
                    if key in dead:  # video upload failed before inference
                        await gemini_text._give_back("audit", kid, model, daily=False)
                    last = f"{model} {kid}: {type(x).__name__} {str(x)[:160]}".replace(key, "<key>")
                    print("   retry:", last[:200], flush=True)
                    continue
                if r.status_code != 200:
                    await gemini_text._give_back("audit", kid, model, daily=False)
                    last = f"{model} {kid}: {r.status_code} {r.text[:500]}".replace(key, "<key>")
                    print("   retry:", " ".join(last.split())[:260], flush=True)
                    continue
                cand = (r.json().get("candidates") or [{}])[0]
                text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts") or []
                               if not p.get("thought"))
                try:
                    res = json.loads(text)
                    if (not isinstance(res.get("issues"), list) or res.get("verdict") not in {"repair", "publish"}
                            or any(not isinstance(issue, dict) for issue in res["issues"])):
                        raise ValueError("invalid audit")
                except (ValueError, KeyError, TypeError, AttributeError):
                    last = f"{model} {kid}: unreadable answer"
                    continue
                res.update(signature=signature, profile=AUDIT_PROFILE, story=sid, title=s.get("title_english"), model=model, key_id=kid, scenes=scenes)
                filename = "audit-focused.json" if focus else ("audit-with-references.json" if reference_review else "audit.json")
                audit_path = out / filename
                tmp = audit_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1))
                tmp.replace(audit_path)
                print(f"## {s.get('title_english')} | {res.get('verdict')} | {model} free key {kid} | drive {bool(link)}")
                for x in res["issues"]:
                    print(f"   {x.get('scene')} {x.get('severity')} {x.get('where')} {x.get('confidence')}: {x.get('seen')}",
                          flush=True)
                return True
        print(f"## {s.get('title_english')} NOT AUDITED: {last}", flush=True)
        return False
    finally:
        for key, (_, name) in uploaded.items():
            await gemini_repair._delete_file(client, key, name)
        if stills_link:
            await gemini_repair.drive_delete(cfg, stills_link)
        await gemini_repair.drive_delete(cfg, link)


async def check_final(story, report, video, *, progress=None):
    """Reuse a verdict only for this version of the actual MP4."""
    def digest():
        with video.open("rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest()

    signature = await asyncio.to_thread(digest)
    path = WORK / story["_id"] / "audit.json"
    cached = json.loads(path.read_text()) if path.exists() else {}
    if cached.get("signature") != signature or cached.get("profile") != AUDIT_PROFILE:
        async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=30)) as client:
            media = story.get("media") or {}
            faults = {str(i): {"image": ((media.get("frame_qc") or {}).get(str(i)) or {}).get("issues", []),
                               "advisory": ((media.get("frame_qc") or {}).get(str(i)) or {}).get("advisory", []),
                               "clip": ((media.get("clip_report") or {}).get(str(i)) or {}).get("reason", "")}
                      for i in range(len(story["script"]["chunks"]))}
            options = {"progress": progress} if progress else {}
            if not await audit(story["_id"], client, faults, signature, **options):
                report["gemini_audit_status"] = "unavailable"
                report["gemini_audit_reason"] = "No valid Gemini verdict returned"
                return
        cached = json.loads(path.read_text())
    merge_findings(story, report, cached)
    if cached.get("verdict") == "repair" and not report.get("audit_issues"):
        report["gemini_audit_status"] = "unavailable"
        report["gemini_audit_reason"] = "Repair verdict without an actionable scene finding"
        path.unlink(missing_ok=True)  # allow the next scheduled attempt to obtain an actionable verdict
        return
    report["gemini_audit_status"] = "reviewed"


def merge_findings(story, report, audit_result):
    chunks = story["script"]["chunks"]
    kinds = {"still": "visual", "motion": "motion", "audio": "voice"}
    for issue in audit_result["issues"]:
        if not isinstance(issue, dict) or issue.get("severity") not in ("critical", "major"):
            continue
        scene = issue.get("scene")
        if type(scene) is not int or not 1 <= scene <= len(chunks) or chunks[scene-1].get("excluded"):
            continue
        kind = kinds.get(issue.get("where"))
        if kind:
            queue = report.setdefault("repair", {}).setdefault(kind, [])
            if scene-1 not in queue:
                queue.append(scene-1)
        report["ok"] = False
        if "gemini_audit" not in report.setdefault("blocking", []):
            report["blocking"].append("gemini_audit")
        report.setdefault("checks", []).append({"name": "gemini_audit", "blocking": True, "ok": False,
            "detail": f"Scene {scene}: {str(issue.get('seen', ''))[:500]}"})
        report.setdefault("audit_issues", []).append(issue)


async def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    ok = True
    async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=30)) as client:
        for sid in sys.argv[1:]:
            ok = await audit(sid, client) and ok
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
