import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from tools import free_audit, paid_repair


def test_concurrent_reservation_and_retries_share_both_caps(monkeypatch, tmp_path):
    ledger = tmp_path / "ledger.json"
    monkeypatch.setattr(paid_repair, "LEDGER", ledger)
    ledger.write_text(json.dumps([{"month": paid_repair.month(), "inr": 430}]))
    def reserve(i):
        edit = {"story": "one", "repair_id": "cycle", "request_id": str(i)}
        try:
            return paid_repair.reserve("edit", 4, 1, [edit])[0]
        except paid_repair.OverBudget:
            return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = [i for i in pool.map(reserve, range(10)) if i]
    assert len(ids) == 5 and paid_repair.spent() == 450
    paid_repair.settle(ids[0], 2, "done")
    first = next(r for r in json.loads(ledger.read_text()) if r.get("id") == ids[0])
    with pytest.raises(paid_repair.OverBudget, match="already"):
        paid_repair.reserve("edit", 1, 1, [first])
    monkeypatch.setattr(paid_repair, "CAP_INR", 500)
    assert reserve("different") is None  # repair cap alone


def test_paid_request_only_image_and_timeout_no_resubmit(monkeypatch, tmp_path):
    from services import gemini_repair
    monkeypatch.setenv("GEMINI_PAID_STILL_REPAIR", "1")
    monkeypatch.setenv("GEMINI_API_KEY_Paid", "mock")
    monkeypatch.setattr(paid_repair, "WORK", tmp_path)
    monkeypatch.setattr(paid_repair, "LEDGER", tmp_path / "ledger.json")
    frame = tmp_path / "01.png"
    Image.new("RGB", (128, 72)).save(frame)
    calls = []
    async def post(self, url, **kw):
        calls.append(url)
        req = kw["json"]["batch"]["input_config"]["requests"]["requests"][0]["request"]
        assert req["generationConfig"]["responseModalities"] == ["IMAGE"]
        assert url.endswith(":batchGenerateContent") and kw["headers"]["x-goog-api-key"] == "mock"
        raise TimeoutError()
    monkeypatch.setattr(paid_repair.httpx.AsyncClient, "post", post)
    for error in (TimeoutError, paid_repair.OverBudget):
        with pytest.raises(error):
            asyncio.run(gemini_repair.edit_still(gemini_repair.Config("u", 1), frame, "fix hands", tmp_path/"out.png"))
    assert len(calls) == 1 and 0 < paid_repair.spent() < 20


def test_audit_targets_real_segments_and_reuses_only_same_final(monkeypatch, tmp_path):
    story = {"_id": "s", "script": {"chunks": [{}, {}, {"excluded": True}]}}
    video = tmp_path / "final.mp4"
    video.write_bytes(b"first")
    monkeypatch.setattr(free_audit, "WORK", tmp_path)
    async def audit(sid, client, faults, signature):
        path = tmp_path/sid/"audit.json"
        path.parent.mkdir(exist_ok=True)
        issues = [{"where": k, "scene": n, "severity": "major", "seen": "wrong anatomy"} for k,n in
                  [("still",1), ("motion",2), ("still",3), ("still",99)]]
        path.write_text(json.dumps({"signature": signature, "profile": free_audit.AUDIT_PROFILE, "issues": issues}))
        return True
    audit_mock = AsyncMock(side_effect=audit)
    monkeypatch.setattr(free_audit, "audit", audit_mock)
    for _ in range(2):
        report = {"ok": True}
        asyncio.run(free_audit.check_final(story, report, video))
        assert report["repair"] == {"visual": [0], "motion": [1]} and not report["ok"]
    assert audit_mock.await_count == 1
    video.write_bytes(b"rebuilt")
    asyncio.run(free_audit.check_final(story, {}, video))
    assert audit_mock.await_count == 2


def test_paid_repair_uses_existing_batch_after_restart(monkeypatch, tmp_path):
    from services import gemini_repair
    monkeypatch.setenv("GEMINI_PAID_STILL_REPAIR", "1")
    monkeypatch.setenv("GEMINI_API_KEY_Paid", "mock")
    frame = tmp_path / "01.png"
    Image.new("RGB", (32,32)).save(frame)
    result = tmp_path / "corrected.png"
    Image.new("RGB", (32,32), "blue").save(result)
    submit, collect = AsyncMock(), AsyncMock(return_value=[result])
    monkeypatch.setattr(paid_repair, "existing_batch", lambda _: "batches/existing")
    monkeypatch.setattr(paid_repair, "submit", submit)
    monkeypatch.setattr(paid_repair, "collect", collect)
    dest = tmp_path/"dest.png"
    assert asyncio.run(gemini_repair.edit_still(gemini_repair.Config("u",1), frame, "fix", dest)) == paid_repair.MODEL
    submit.assert_not_awaited()
    assert collect.await_args.args[1] == "batches/existing" and dest.read_bytes() == result.read_bytes()


def test_audit_never_selects_paid_alias_and_protects_script_slots(monkeypatch):
    from types import SimpleNamespace
    from services import gemini, gemini_repair, gemini_text
    monkeypatch.setenv("GEMINI_API_KEY_Paid", "paid")
    monkeypatch.setattr(gemini, "gemini_keys", lambda: ["paid", "free"])
    assert gemini_repair._keys() == ["free"]
    settings = SimpleNamespace(update_one=AsyncMock(return_value=SimpleNamespace(modified_count=1)))
    monkeypatch.setattr(gemini_text, "db", SimpleNamespace(settings=settings))
    for model in gemini.TEXT_MODELS:
        asyncio.run(gemini_text._reserve("audit", "kid", model))
        condition = next(v for k,v in settings.update_one.await_args.args[0].items() if ".audit:kid" in k)
        assert condition["$not"]["$gte"] == gemini_repair._per_model_day() // 2


def test_free_review_includes_both_drive_links_and_character_reference(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import httpx
    import pipeline
    import db as database
    from services import gemini, gemini_repair, gemini_text

    sid = "audit-fixture"
    portrait = tmp_path / "portrait.png"
    Image.new("RGB", (32, 32), "blue").save(portrait)
    frames = tmp_path / "frames" / sid
    frames.mkdir(parents=True)
    Image.new("RGB", (32, 32), "red").save(frames / "00.png")
    story = {"title_english": "Audit", "characters": [
        {"id": "kapila", "name": "Kapila", "description": "Shoulder-length black hair"}],
        "library_refs": {"kapila": str(portrait)},
        "script": {"chunks": [{"cast": ["kapila"], "voiceover": "Speech"}]}}
    monkeypatch.setattr(database, "db", SimpleNamespace(
        stories=SimpleNamespace(find_one=AsyncMock(return_value=story)),
        settings=SimpleNamespace(find_one=AsyncMock(return_value={}))))
    monkeypatch.setattr(free_audit, "WORK", tmp_path / "audit")
    monkeypatch.setattr(pipeline, "MEDIA_ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "_load_channel", AsyncMock(return_value={}))
    monkeypatch.setattr(pipeline.media, "ffprobe_duration", lambda path: 7)
    monkeypatch.setattr(gemini_text, "_reserve", AsyncMock(return_value=True))
    monkeypatch.setattr(gemini_repair, "_keys", lambda: ["free"])
    monkeypatch.setattr(gemini_repair, "_upload_video", AsyncMock(return_value=("video-uri", "files/a")))
    monkeypatch.setattr(gemini_repair, "_delete_file", AsyncMock())
    remove = AsyncMock()
    monkeypatch.setattr(gemini_repair, "drive_delete", remove)

    async def drive_link(cfg, path, mime="video/mp4"):
        if mime == "application/pdf":
            assert path.read_bytes().startswith(b"%PDF")
            return "https://drive.google.com/file/d/stills/view"
        return "https://drive.google.com/file/d/video/view"

    monkeypatch.setattr(gemini_repair, "drive_link", drive_link)

    def reply(request):
        assert request.url.path.endswith("/" + gemini.TEXT_MODELS[0] + ":generateContent")
        parts = json.loads(request.content)["contents"][0]["parts"]
        assert parts[0]["fileData"]["fileUri"] == "video-uri"
        assert sum("inlineData" in part for part in parts) == 2
        prompt = parts[-1]["text"]
        assert "https://drive.google.com/file/d/stills/view" in prompt
        assert "https://drive.google.com/file/d/video/view" in prompt
        assert "Shoulder-length black hair" in prompt
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": '{"verdict":"publish","issues":[]}'}]}}]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            return await free_audit.audit(sid, client, reference_review=True)

    assert asyncio.run(run())
    assert remove.await_count == 2


def test_auto_paid_batch_respects_available_budget_and_resumes_by_scene(monkeypatch, tmp_path):
    from services import gemini_repair

    monkeypatch.setenv("GEMINI_API_KEY_Paid", "mock")
    edits = [{"request_id": f"r{i}", "repair_id": "one", "scene": i} for i in (1, 2, 3, 4)]
    monkeypatch.setattr(paid_repair, "existing_batch", lambda rid: "batches/old" if rid == "r3" else None)
    monkeypatch.setattr(paid_repair, "available_images", lambda _: 2)
    submit = AsyncMock(return_value="batches/new")
    monkeypatch.setattr(paid_repair, "submit", submit)

    async def collect(client, batch, wait, request_ids):
        if batch == "batches/old":
            assert request_ids == {"r3"}
            return [tmp_path / "02.old.png"]
        assert request_ids == {"r1", "r2"}
        return [tmp_path / "01.new.png", tmp_path / "00.new.png"]

    monkeypatch.setattr(paid_repair, "collect", collect)
    candidates = asyncio.run(gemini_repair.edit_stills(edits))
    assert {i: p.name for i, p in candidates.items()} == {0: "00.new.png", 1: "01.new.png", 2: "02.old.png"}
    assert submit.await_args.args[1] == edits[:2]


def test_audit_retry_applies_only_to_current_cut(monkeypatch):
    from types import SimpleNamespace
    import pipeline
    import tasks

    retry = {"final": "verified-file-v1", "attempt": 1, "allow_repair": True}
    story = {"media": {"final": "verified-file-v2", "audit_retry": retry}}
    monkeypatch.setattr(tasks, "db", SimpleNamespace(stories=SimpleNamespace(find_one=AsyncMock(return_value=story))))
    gate = AsyncMock()
    monkeypatch.setattr(pipeline, "quality_gate", gate)
    job = {"ref_id": "s", "payload": {"final": retry["final"], "attempt": 1}}
    asyncio.run(tasks.run_audit_recheck_job(job, AsyncMock()))
    gate.assert_not_awaited()
    story["media"]["final"] = retry["final"]
    progress = AsyncMock()
    asyncio.run(tasks.run_audit_recheck_job(job, progress))
    gate.assert_awaited_once_with("s", allow_repair=True, audit_attempt=1, run_gemini=True, audit_progress=progress)


def test_audit_and_repair_can_start_while_production_slots_are_full(monkeypatch):
    from types import SimpleNamespace
    import job_queue

    async def find():
        for i in range(job_queue.RENDER_SLOTS):
            yield {"ref_id": str(i), "type": "produce"}
    claim = AsyncMock()
    jobs = SimpleNamespace(find=lambda *a: find(), find_one_and_update=claim)
    monkeypatch.setattr(job_queue, "db", SimpleNamespace(jobs=jobs))
    monkeypatch.setattr(job_queue, "_fair_share", AsyncMock(return_value=None))
    monkeypatch.setattr(job_queue, "production_locked", AsyncMock(return_value={}))
    asyncio.run(job_queue._claim_next(0))
    query = claim.await_args.args[0]
    assert query["type"] == {"$nin": ["produce"]}
    assert query["$nor"] == [{"ref_id": {"$in": [str(i) for i in range(job_queue.RENDER_SLOTS)]}}]


def test_review_backlog_queues_legacy_cut_only_once(monkeypatch):
    from types import SimpleNamespace
    import job_queue
    from services import autopilot

    monkeypatch.setenv("GEMINI_PAID_STILL_REPAIR", "1")
    monkeypatch.setenv("GEMINI_REPAIR_ENABLED", "1")
    story = {"_id": "s", "status": "in_review", "media": {"final": "cut", "quality": {"ok": True}}}

    class Cursor:
        def sort(self, *args):
            return self

        async def __aiter__(self):
            yield story

    update = AsyncMock(return_value=SimpleNamespace(matched_count=1))
    finder = lambda *a: Cursor()
    jobs = SimpleNamespace(count_documents=AsyncMock(side_effect=[0, 1]))
    monkeypatch.setattr(autopilot, "db", SimpleNamespace(stories=SimpleNamespace(find=finder, update_one=update), jobs=jobs))
    enqueue = AsyncMock(return_value="audit-job")
    monkeypatch.setattr(job_queue, "enqueue", enqueue)
    assert asyncio.run(autopilot._queue_audit_recheck())["audits"] == 1
    assert asyncio.run(autopilot._queue_audit_recheck())["busy"] == 1
    assert enqueue.await_args.kwargs["payload"] == {"final": "cut", "attempt": 0}
    assert update.await_args.args[1]["$set"]["media.audit_retry"]["allow_repair"] is True
