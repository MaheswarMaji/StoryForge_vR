import asyncio
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from services import studio_local, targeted_recovery as recovery


def test_studio_recover_only_matching_complete_revision(tmp_path):
    p = tmp_path / "scenes/S020/r001"
    p.mkdir(parents=True)
    (p / "candidate.png").write_bytes(b"frame")
    st = {"request": {"key": "S020", "kind": "scene"}, "status": "running",
          "output_sha256": hashlib.sha256(b"frame").hexdigest()}
    (p / "job.json").write_text(json.dumps(st))
    assert not studio_local._completed_scene(tmp_path, "S020", "r001")
    st["status"] = "complete"
    (p / "job.json").write_text(json.dumps(st))
    assert studio_local._completed_scene(tmp_path, "S020", "r001")["sha256"] == st["output_sha256"]
    assert not studio_local._completed_scene(tmp_path, "S020", "r002")


def test_resume_skips_applied_and_retains_rejected(monkeypatch, tmp_path):
    import pipeline
    story = {"_id": "s", "hold": True, "status": "needs_rework", "script": {"chunks": [{}, {}]},
             "media": {"final": "cut", "final_stale": True}}
    for sub, name in [("frames", "00.png"), ("clips", "00.mp4")]:
        p = tmp_path/sub/"s"/name
        p.parent.mkdir(parents=True)
        p.write_bytes(b"already-applied")
    sha = hashlib.sha256(b"already-applied").hexdigest()
    job = {"_id": "j", "ref_id": "s", "payload": {"targeted_recovery":{"final":"cut","items":[{"index":0},{"index":1}]}},
           "recovery":{"steps":{"0":{"complete":True,"frame_sha":sha,"clip_sha":sha},"1":{"issues":["wrong arms"]}}}}
    stories = SimpleNamespace(update_one=AsyncMock())
    monkeypatch.setattr(recovery, "db", SimpleNamespace(stories=stories))
    monkeypatch.setattr(pipeline, "MEDIA_ROOT", tmp_path)
    for name in ["_load_story","_load_channel","_segment_ctx"]:
        monkeypatch.setattr(pipeline, name, AsyncMock(return_value=story))
    regen = AsyncMock()
    monkeypatch.setattr(pipeline, "regenerate_segment", regen)
    asyncio.run(recovery.run(job, AsyncMock()))
    regen.assert_not_awaited()
    assert stories.update_one.await_args.args[1]["$set"]["media.targeted_recovery_issues"] == {"2":["wrong arms"]}


def test_recompiled_cut_only_audited_on_restart(monkeypatch):
    import pipeline
    story = {"hold":True,"script":{"chunks":[]},"media":{"final":"new-cut","final_stale":False}}
    job = {"_id":"j", "ref_id":"s", "payload":{"targeted_recovery":{"final":"old-cut","items":[]}},
           "recovery":{"compiling":True}}
    for name in ["_load_story","_load_channel","_segment_ctx"]:
        monkeypatch.setattr(pipeline,name,AsyncMock(return_value=story))
    compile_ = AsyncMock()
    monkeypatch.setattr(pipeline,"recompile",compile_)
    monkeypatch.setattr(pipeline,"quality_gate",AsyncMock(return_value={"ok":True,"gemini_audit_status":"reviewed"}))
    writer = SimpleNamespace(update_one=AsyncMock())
    monkeypatch.setattr(recovery,"db",SimpleNamespace(jobs=writer,stories=writer))
    asyncio.run(recovery.run(job,AsyncMock()))
    compile_.assert_not_awaited()
    pipeline.quality_gate.assert_awaited_once()
