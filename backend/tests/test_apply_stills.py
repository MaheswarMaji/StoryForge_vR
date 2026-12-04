"""Reviewed stills go in as one job, and a re-run of that job never brings the old picture back."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock


def test_apply_is_idempotent(monkeypatch, tmp_path):
    import pipeline
    frame, src = tmp_path / "00.png", tmp_path / "new.png"
    frame.write_bytes(b"old")
    src.write_bytes(b"new")
    stories = SimpleNamespace(update_one=AsyncMock())
    monkeypatch.setattr(pipeline, "db", SimpleNamespace(stories=stories))
    for _ in range(2):      # the second run is the job recovered after a restart
        asyncio.run(pipeline._edit_frame({"story": {"_id": "s"}}, 0, {}, frame, {"op": "apply", "still": str(src)}))
        assert frame.read_bytes() == b"new" and (tmp_path / "00.prev.png").read_bytes() == b"old"
    assert stories.update_one.await_count == 1


def test_many_scenes_one_stitch(monkeypatch):
    import pipeline
    one, stitch = AsyncMock(), AsyncMock()
    monkeypatch.setattr(pipeline, "regenerate_segment", one)
    monkeypatch.setattr(pipeline, "recompile", stitch)
    asyncio.run(pipeline.apply_stills("s", [{"index": i, "still": "x", "camera_only": i == 1} for i in range(3)], None))
    assert one.await_count == 3 and stitch.await_count == 1
    assert all(c.kwargs["assemble"] is False and c.kwargs["gate"] is False for c in one.await_args_list)
    assert [c.kwargs["payload"]["camera_only"] for c in one.await_args_list] == [False, True, False]


def test_the_api_cannot_pass_a_file_path():
    from pipeline import EDIT_OPS
    assert "apply" not in EDIT_OPS      # routes.regen_segment accepts only EDIT_OPS and undo
