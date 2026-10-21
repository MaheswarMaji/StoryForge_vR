#!/usr/bin/env python
"""Acceptance test of the OpenArt roadmap (items 1,2,3,5,6,7,8,9,10) and the 2026-10-20 review fixes, end to end
through the LIVE API and job queue (owner request: "give me assurance that everything is in place").

One fresh story drives every feature; each check is objective (files, streams, database fields), recorded as
PASS / FAIL / SKIP with evidence, written to ops/acceptance_openart_20261020.md and sent to Telegram.
No wallet charge: the render jobs are queued directly. Runs unattended (systemd), ~3-4 h of GPU.
"""
import asyncio, datetime, json, os, subprocess, sys, time, uuid
from pathlib import Path

BACKEND = Path.home() / "apps/storyforge/backend"
sys.path.insert(0, str(BACKEND)); os.chdir(BACKEND)
import dotenv  # noqa: E402
dotenv.load_dotenv(BACKEND / ".env")
OPS = Path.home() / "apps/storyforge/ops"
REPORT = OPS / "acceptance" / f"acceptance_{time.strftime('%Y%m%d')}.md"  # weekly self-test (timer storyforge-selftest)
FP = str(Path.home() / "studio/bin/ffprobe")
DRIVER = Path.home() / "studio/projects/episode_001/03_motion/S001/driver.mp4"   # read-only use
API = "http://127.0.0.1:8001"
results, log_lines = [], []


def log(m):
    m = f"{time.strftime('%H:%M:%S')} {m}"; print(m, flush=True); log_lines.append(m)


def record(item, check, status, evidence=""):
    results.append((item, check, status, str(evidence)[:300])); log(f"[{status}] {item} · {check} · {str(evidence)[:200]}")


def streams(path) -> dict:
    out = subprocess.run([FP, "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", str(path)],
                         capture_output=True, text=True).stdout
    return {s["codec_type"]: float(s.get("duration") or 0) for s in json.loads(out or "{}").get("streams", [])}


async def wait_job(db, job_id, label, hours=6):
    if not job_id:
        log(f"{label}: not queued")
        return {"status": "not queued"}
    t0 = time.time()
    while True:
        j = await db.jobs.find_one({"_id": job_id})
        if j and j["status"] in ("done", "failed", "cancelled"):
            log(f"{label}: {j['status']} in {(time.time() - t0) / 60:.0f} min {str(j.get('error') or '')[:200]}")
            return j
        if time.time() - t0 > hours * 3600:
            return {"status": "timeout"}
        await asyncio.sleep(30)


async def main():
    import httpx
    from db import db
    from auth import admin_emails
    from job_queue import enqueue
    from services import agents
    from services.ocr import MEDIA_ROOT

    token = "acc-" + uuid.uuid4().hex
    admin = await db.users.find_one({"email": next(iter(admin_emails()))})
    await db.user_sessions.insert_one({"session_token": token, "user_id": admin["user_id"], "email": admin["email"],
                                       "expires_at": datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=14)})
    c = httpx.AsyncClient(base_url=API, headers={"Authorization": f"Bearer {token}"}, timeout=120)
    sid = None
    try:
        # ---------- 6 templates · 7 art style · 2 Smart Shot · 1 standard characters ----------
        r = await c.get("/api/templates")
        tpl = next((t for t in r.json().get("templates", []) if t["id"] == "puranic_legend"), None)
        record("6 Templates", "template catalog served", "PASS" if tpl else "FAIL", f"{len(r.json().get('templates', []))} templates")
        prompt = tpl["prompt"].replace("{topic}", "Shiva and Parvati bless young Ganesha on Mount Kailash; Ganesha "
                                       "circles his parents to win the race against Kartikeya") if tpl else "Shiva and Ganesha"
        r = await c.post("/api/stories/create", json={
            "title": "Acceptance — गणेश परिक्रमा", "source_text": prompt, "channel_key": "vt-mythology_moral",
            "length_seconds": 45, "mode": "clip", "clip_coverage": "full", "clip_engine": "studio",
            "template": "puranic_legend",
            "render": {"art_style": "anime_2d", "multishot": "key", "sfx": "auto", "transition": "dissolve", "finish": "cinematic"}})
        r.raise_for_status()
        sid = r.json()["story_id"]
        log(f"story {sid}")
        sj = await db.jobs.find_one({"ref_id": sid, "type": "script"}, sort=[("created_at", -1)])
        await wait_job(db, sj["_id"], "script", 1)
        s = await db.stories.find_one({"_id": sid})
        chunks = (s.get("script") or {}).get("chunks") or []
        record("6 Templates", "story records its template", "PASS" if s.get("template") == "puranic_legend" else "FAIL", s.get("template"))
        record("Fix: Devanagari", "narration in Devanagari", "PASS" if agents.voiceover_script_ok(s["script"], "hi") else "FAIL",
               chunks[0].get("voiceover", "")[:60] if chunks else "no script")
        import tasks as _tasks
        q = _tasks._script_quality_issues(s["script"], 45)
        record("Fix: scene visuals", "scene prompts are distinct events (no repeated portraits)",
               "PASS" if "repetitive_visuals" not in q else "FAIL", [str(ch.get("video_prompt") or "")[:70] for ch in chunks[:3]])
        record("Fix: duplicates", "no repeated narration lines", "PASS" if "duplicate_voiceovers" not in q else "FAIL", q.get("duplicate_voiceovers"))
        lessons = sum((ch.get("beat") or "") == "lesson" for ch in chunks)
        record("Fix: lesson padding", "at most one lesson scene", "PASS" if lessons <= 1 else "FAIL", f"{lessons} lesson scenes")
        libc = [(ch.get("name"), ch.get("library_id")) for ch in s.get("characters") or []]
        std = [n for n, lid in libc if str(lid or "").startswith("std_")]
        record("1 Character library", "story characters matched to standard characters", "PASS" if std else "FAIL", libc)
        shots = [ch.get("shot") for ch in chunks if ch.get("shot")]
        record("7 Camera control", "script writer sets shot angles", "PASS" if shots else "FAIL", shots)
        groups = [ch.get("group") for ch in chunks if ch.get("group") is not None]
        record("2 Smart Shot", "key scenes split into shots at script time", "PASS" if groups else "SKIP",
               f"{len(groups)} shot chunks" if groups else "no key scene had two 5+-word sentences")

        # ---------- 3 Director edits before the render ----------
        r = await c.patch(f"/api/stories/{sid}/scenes/0", json={"shot": "low_angle", "camera": "orbit", "sfx": ["wind"]})
        s = await db.stories.find_one({"_id": sid})
        ch0 = s["script"]["chunks"][0]
        ok = r.status_code == 200 and ch0.get("shot") == "low_angle" and ch0.get("camera") == "orbit" and ch0.get("sfx") == ["wind"]
        record("3 Director", "scene shot/camera/SFX edit saved", "PASS" if ok else "FAIL", r.text[:120])
        r = await c.patch(f"/api/stories/{sid}/scenes/0", json={"camera": "spin"})
        record("3 Director", "invalid camera rejected", "PASS" if r.status_code == 400 else "FAIL", r.status_code)
        n_before = len(s["script"]["chunks"])
        long_i = next((i for i, ch in enumerate(s["script"]["chunks"]) if ch.get("group") is None
                       and len(str(ch.get("voiceover", "")).split()) >= 12 and i > 0), None)
        if long_i is not None and n_before < 24:
            r = await c.post(f"/api/stories/{sid}/scenes/{long_i}/split")
            s = await db.stories.find_one({"_id": sid})
            record("2 Smart Shot", "director split of one scene", "PASS" if r.status_code == 200 and len(s["script"]["chunks"]) > n_before
                   else ("SKIP" if r.status_code == 400 else "FAIL"), r.text[:160])
        else:
            record("2 Smart Shot", "director split of one scene", "SKIP", "no long unsplit scene")
        chunks = s["script"]["chunks"]
        talk = next((i for i, ch in enumerate(chunks) if ch.get("cast")), 0)
        r = await c.patch(f"/api/stories/{sid}/scenes/{talk}", json={"lipsync": True})
        record("9 Lip-sync", "scene marked talking", "PASS" if r.status_code == 200 else "FAIL", f"scene {talk + 1}: {r.text[:100]}")
        mt = len(chunks) - 1 if len(chunks) - 1 != talk else max(0, len(chunks) - 2)
        with open(DRIVER, "rb") as f:
            r = await c.post(f"/api/stories/{sid}/scenes/{mt}/motion-reference", files={"file": ("driver.mp4", f, "video/mp4")})
        record("10 Motion transfer", "motion reference uploaded", "PASS" if r.status_code == 200 else "FAIL", f"scene {mt + 1}: {r.text[:120]}")

        # ---------- full render ----------
        await db.stories.update_one({"_id": sid}, {"$set": {"status": "rendering", "stage": "Queued", "error": ""}})
        pj = await enqueue("produce", sid, "Acceptance test (OpenArt features)")
        j = await wait_job(db, pj, "produce", 8)
        s = await db.stories.find_one({"_id": sid})
        m = s.get("media") or {}
        final = MEDIA_ROOT / "final" / f"{sid}.mp4"
        record("Render", "produce finished with a final video", "PASS" if j["status"] == "done" and final.exists() else "FAIL",
               f"{j['status']} · {s.get('status')} · {s.get('stage')}")
        if final.exists():
            st = streams(final)
            record("Fix: frozen picture", "final video stream as long as audio", "PASS" if abs(st.get("video", 0) - st.get("audio", 0)) < 0.6 else "FAIL", st)
        clips = sorted((MEDIA_ROOT / "clips" / sid).glob("*.mp4"))
        short = [p.name for p in clips if (lambda d: d.get("video", 0) < d.get("audio", 0) - 0.6)(streams(p))]
        record("Fix: frozen picture", "every scene clip's video covers its narration", "PASS" if clips and not short else "FAIL",
               f"{len(clips)} clips, short: {short}")
        rep = m.get("clip_report") or {}
        parts = {k: v.get("parts") for k, v in rep.items() if v.get("parts")}
        record("Fix: motion/narration sync", "scenes animated in narration-synced parts", "PASS" if any((p or 0) > 1 for p in parts.values()) else "FAIL", parts)
        lip = (rep.get(str(talk)) or {}).get("lipsync")
        record("9 Lip-sync", "lip-sync applied in the render", "PASS" if lip == "done" else ("SKIP" if lip and "no_face" in lip.lower() or "NO_FACE" in str(lip) else "FAIL"),
               lip)
        mtr = rep.get(str(mt)) or {}
        record("10 Motion transfer", "scene animated from the driver video",
               "PASS" if mtr.get("motion_transfer") and mtr.get("status") == "animated" else "FAIL", {k: mtr.get(k) for k in ("motion_transfer", "status", "reason")})
        sfx = m.get("sfx") or {}
        record("5 SFX", "sound effects placed under scenes", "PASS" if sfx.get("scenes") else "FAIL",
               [p for p in sfx.get("placements", []) if p.get("sfx")][:4])
        vq = m.get("voice_qc") or {}
        ratios = {k: v.get("ratio") for k, v in vq.items()}
        record("Fix: voice", "narration QC ran on every scene and passed", "PASS" if vq and all(v.get("ok") for v in vq.values()) else ("FAIL" if vq else "SKIP"), ratios)
        fq = m.get("frame_qc") or {}
        record("Character QC", "frame QC ran (no skipped checks)", "PASS" if fq and not any(v.get("skipped") for v in fq.values()) else "FAIL",
               {k: v.get("ok") for k, v in fq.items()})
        an = s.get("asset_needs") or {}
        record("Asset library (two-way)", "needs planned: library matches / new subjects", "PASS" if an.get("locations") else "FAIL",
               {"locations": [(l.get("name"), l.get("library") or "NEW") for l in an.get("locations", [])], "supplied": an.get("supplied")})
        harvested = await db.assets.count_documents({"source_story": sid})
        record("Asset library (two-way)", "approved scenes/characters harvested", "PASS" if harvested else "FAIL", f"{harvested} assets")

        # ---------- 8 image edits + 3 motion re-take, after the render ----------
        frame0 = MEDIA_ROOT / "frames" / sid / "00.png"
        before = frame0.stat().st_mtime if frame0.exists() else 0
        r = await c.post(f"/api/stories/{sid}/segments/0/regenerate", json={"kind": "edit", "edit": {"op": "relight", "prompt": "warm golden sunset light from the left"}})
        jj = await wait_job(db, r.json().get("job_id"), "image edit (relight)", 2) if r.status_code == 200 else {"status": f"http {r.status_code}"}
        s = await db.stories.find_one({"_id": sid})
        edits = ((s.get("media") or {}).get("image_edits") or {}).get("0") or []
        ok = jj["status"] == "done" and frame0.exists() and frame0.stat().st_mtime > before and frame0.with_suffix(".prev.png").exists() and edits
        record("8 Image edits", "relight applied to scene 1 (old still kept)", "PASS" if ok else "FAIL", f"{jj['status']} · edits {len(edits)}")
        bg = await db.assets.find_one({"kind": "background", "category": {"$nin": ["story_scenes"]}})
        if bg:
            r = await c.post(f"/api/stories/{sid}/segments/0/regenerate", json={"kind": "edit", "edit": {"op": "background_ref", "asset_id": bg["_id"]}})
            jj = await wait_job(db, r.json().get("job_id"), "library background", 2) if r.status_code == 200 else {"status": f"http {r.status_code}"}
            record("8 Image edits", "background replaced from the asset library", "PASS" if jj["status"] == "done" else "FAIL", f"{bg['_id']}: {jj['status']}")
        else:
            record("8 Image edits", "background replaced from the asset library", "SKIP", "no library background yet")
        retakes_before = int(((s.get("media") or {}).get("retakes") or {}).get(str(talk), 0))
        r = await c.post(f"/api/stories/{sid}/segments/{talk}/regenerate", json={"kind": "motion", "notes": "the character raises both hands in blessing"})
        jj = await wait_job(db, r.json().get("job_id"), "motion re-take", 3) if r.status_code == 200 else {"status": f"http {r.status_code}"}
        s = await db.stories.find_one({"_id": sid})
        rt = int(((s.get("media") or {}).get("retakes") or {}).get(str(talk), 0))
        record("3 Director", "motion re-take with direction rendered", "PASS" if jj["status"] == "done" and rt > retakes_before else "FAIL", f"{jj['status']} · retake {rt}")

        # ---------- 1 character library: own character + GPU portrait ----------
        r = await c.post("/api/characters", json={"name": "ZZ Acceptance Hero", "description": "a young Indian archer prince with a golden crown and a blue sash, human face"})
        cid = r.json().get("id") if r.status_code == 200 else None
        if cid:
            r = await c.post(f"/api/characters/{cid}/portrait/generate", json={})
            jj = await wait_job(db, r.json().get("job_id"), "character portrait", 2) if r.status_code == 200 else {"status": f"http {r.status_code}"}
            ch = await db.characters.find_one({"_id": cid})
            record("1 Character library", "own character + portrait rendered", "PASS" if jj["status"] == "done" and ch.get("portrait") else "FAIL", jj["status"])
            await c.delete(f"/api/characters/{cid}")
        else:
            record("1 Character library", "own character + portrait rendered", "FAIL", r.text[:120])
        r = await c.get("/api/characters?style=anime_2d")
        record("1 Character library", "standard characters listed", "PASS" if len(r.json().get("standard", [])) >= 40 else "FAIL", f"{len(r.json().get('standard', []))} standard")
        r = await c.get("/api/assets/stats")
        record("Asset library (two-way)", "asset API live", "PASS" if r.status_code == 200 else "FAIL", r.text[:160])
    except Exception as e:
        record("Harness", "test run", "FAIL", f"{type(e).__name__}: {e}")
    finally:
        await c.aclose()
        await db.user_sessions.delete_many({"session_token": token})

    n = {k: sum(1 for r in results if r[2] == k) for k in ("PASS", "FAIL", "SKIP")}
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join([
        "# Acceptance test — OpenArt roadmap + review fixes (live API, end to end)", "",
        f"- Story `{sid}` · {n['PASS']} PASS · {n['FAIL']} FAIL · {n['SKIP']} SKIP · finished {time.strftime('%Y-%m-%d %H:%M')}", "",
        "| Item | Check | Result | Evidence |", "|---|---|---|---|",
        *[f"| {a} | {b} | **{c_}** | {d.replace('|', '/')} |" for a, b, c_, d in results],
        "", "## Log", "```", *log_lines, "```"]) + "\n")
    import health
    icon = {"PASS": "✅", "FAIL": "❌", "SKIP": "➖"}
    health.telegram(f"🧪 StoryForge acceptance test: {n['PASS']} pass · {n['FAIL']} fail · {n['SKIP']} skip\n"
                    + "\n".join(f"{icon[c_]} {a}: {b}" for a, b, c_, _ in results)
                    + f"\nReport: ops/acceptance/{REPORT.name} · story {health.PUBLIC_URL}/stories/{sid}")


if __name__ == "__main__":
    asyncio.run(main())
