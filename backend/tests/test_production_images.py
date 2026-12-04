import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from services import production_images as production
from tools import paid_repair as paid


def test_lifetime_video_and_category_limits_include_old_repairs(monkeypatch, tmp_path):
    ledger = tmp_path / "ledger.json"
    monkeypatch.setattr(paid, "LEDGER", ledger)
    ledger.write_text(json.dumps([{"month": "old", "story": "s", "inr": 1.9}]))
    for kind, limit in (("portrait", 8), ("scene", 10), ("repair", 5)):
        edits = [{"story": "s", "purpose": kind, "repair_id": "new", "request_id": f"{kind}:{i}"} for i in range(limit)]
        paid.reserve("test", 1.9, limit, edits)
        with pytest.raises(paid.OverBudget):
            paid.reserve("test", 1.9, 1, [{"story": "s", "purpose": kind, "repair_id": "another"}])
    assert sum(r["inr"] for r in json.loads(ledger.read_text())) == pytest.approx(45.6)
    ledger.write_text(json.dumps([{"month": "old", "story": "s", "inr": 48.5}]))
    with pytest.raises(paid.OverBudget):
        paid.reserve("test", 1.9, 1, [{"story": "s", "purpose": "scene"}])


def test_new_image_has_full_story_and_no_base_frame():
    story = {"_id": "s", "title_english": "Example", "characters": [{"id": "a", "description": "five years old"}]}
    context = production.context(story, [{"voiceover": "first"}, {"voiceover": "last"}], "painted")
    e = production.edit(story, "scene", 1, context, "wave", [], (1920, 1080))
    request, size = paid.request(e)
    assert size == (1920, 1080) and request["generationConfig"]["responseModalities"] == ["IMAGE"]
    text = request["contents"][0]["parts"][0]["text"]
    assert all(t in text for t in ("first", "last", "five years old", "wave"))


def test_scene_selection_and_install(monkeypatch, tmp_path):
    story = {"_id": "s", "characters": []}
    chunks = [{"visual": str(i)} for i in range(13)]
    chunks[0]["excluded"], chunks[1]["scene_kind"] = True, "map"
    source = tmp_path / "candidate.png"
    Image.new("RGB", (16, 9)).save(source)
    async def images(edits, note):
        assert [e["scene"] for e in edits] == list(range(13, 3, -1))
        return {12: source}
    monkeypatch.setattr(production, "generate", images)
    monkeypatch.setattr(production.gemini_text, "json_call", AsyncMock(return_value={"scenes": list(range(13, 0, -1))}))
    monkeypatch.setattr(production, "db", SimpleNamespace(stories=SimpleNamespace(update_one=AsyncMock())))
    asyncio.run(production.scenes(story, chunks, "paint", "16:9", tmp_path, AsyncMock()))
    assert story["media"]["paid_scene_indices"] == [12]
    assert (tmp_path / "frames/s/12.png").read_bytes() == source.read_bytes()


def test_paid_portrait_is_adopted_only_after_review(monkeypatch, tmp_path):
    src = tmp_path / "portrait.png"
    Image.new("RGB", (8, 8)).save(src)
    story = {"_id": "s", "characters": [{"id": "a"}, {"id": "b"}]}
    monkeypatch.setattr(production, "generate", AsyncMock(return_value={0: src, 1: src}))
    monkeypatch.setattr(production, "portrait_verdict", AsyncMock(side_effect=[{"ok": False}, {"ok": True}]))
    monkeypatch.setattr(production, "db", SimpleNamespace(stories=SimpleNamespace(update_one=AsyncMock())))
    asyncio.run(production.portraits(story, [{"cast": ["a", "b"]}], "paint", AsyncMock()))
    assert story["library_refs"] == {"b": str(src)}


def test_child_portrait_qc_catches_boy_with_moustache(monkeypatch, tmp_path):
    from services import portrait_qc, vision_qc
    path = tmp_path / "boy.png"
    Image.new("RGB", (16, 16)).save(path)
    monkeypatch.setattr(portrait_qc, "CACHE", tmp_path / "qc.json")
    judge = AsyncMock(return_value={"facial_hair": True})
    monkeypatch.setattr(vision_qc, "_ask", judge)
    story = {"characters": [{"id": "boy", "description": "5-year-old prince"}], "library_refs": {"boy": str(path)}}
    assert "child portrait has facial hair" in asyncio.run(portrait_qc.problems(story, [{"cast": ["boy"]}]))[0]
    judge.assert_awaited_once()


def test_inconsistent_gemini_verdict_does_not_certify_cut(monkeypatch, tmp_path):
    import hashlib
    from tools import free_audit
    video = tmp_path / "cut.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr(free_audit, "WORK", tmp_path)
    cache = tmp_path / "s/audit.json"
    cache.parent.mkdir()
    cache.write_text(json.dumps({"signature": hashlib.sha256(video.read_bytes()).hexdigest(),
                                "profile": free_audit.AUDIT_PROFILE, "issues": [], "verdict": "repair"}))
    report = {"ok": True}
    asyncio.run(free_audit.check_final({"_id": "s", "script": {"chunks": [{}]}}, report, video))
    assert report["gemini_audit_status"] == "unavailable"
    assert not cache.exists()
