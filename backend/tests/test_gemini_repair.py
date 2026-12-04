"""Gemini (Flash) repair: quota balance with the scripts, the review request, the still edit fallback, and how its
results reach the existing local repair (services/gemini_repair, pipeline._try_gemini_repairs)."""
import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest


class FakeSettings:
    """db.settings with the operators the repair ledger uses ($not/$gte filters, $inc, $max, $setOnInsert)."""

    def __init__(self):
        self.doc = None

    @staticmethod
    def _get(doc, path):
        for part in path.split("."):
            doc = (doc or {}).get(part) if isinstance(doc, dict) else None
        return doc

    @staticmethod
    def _set(doc, path, value):
        *parents, last = path.split(".")
        for part in parents:
            doc = doc.setdefault(part, {})
        doc[last] = value

    async def find_one(self, query):
        return self.doc

    async def update_one(self, query, update, upsert=False):
        if self.doc is None:
            if not upsert:
                return SimpleNamespace(modified_count=0)
            self.doc = dict(update.get("$setOnInsert") or {})
            return SimpleNamespace(modified_count=0)
        for path, cond in query.items():
            if path == "key":
                continue
            value = self._get(self.doc, path)
            if isinstance(cond, dict) and "$not" in cond and value is not None and value >= cond["$not"]["$gte"]:
                return SimpleNamespace(modified_count=0)
        for path, n in (update.get("$inc") or {}).items():
            self._set(self.doc, path, (self._get(self.doc, path) or 0) + n)
        for path, n in (update.get("$max") or {}).items():
            self._set(self.doc, path, max(self._get(self.doc, path) or 0, n))
        return SimpleNamespace(modified_count=1)


@pytest.fixture(autouse=True)
def repair_mode(monkeypatch):
    # Exercise the legacy fallback independently of the deployment's feature switch.
    monkeypatch.setenv("GEMINI_PAID_STILL_REPAIR", "0")


@pytest.fixture
def ledger(monkeypatch):
    from services import gemini, gemini_repair
    fake = FakeSettings()
    monkeypatch.setattr(gemini_repair, "db", SimpleNamespace(settings=fake))
    monkeypatch.setattr(gemini, "_quota_day", lambda: "D")
    monkeypatch.setattr(gemini, "gemini_keys", lambda: ["k1", "k2"])
    monkeypatch.setattr(gemini, "_SPENT", {})
    monkeypatch.setenv("GEMINI_REPAIR_ENABLED", "1")
    return fake


def day(fake):
    return fake.doc["days"]["D"]


def test_config_needs_the_switch_and_a_key(monkeypatch):
    from services import gemini, gemini_repair
    monkeypatch.setattr(gemini, "gemini_keys", lambda: ["k1"])
    monkeypatch.delenv("GEMINI_REPAIR_ENABLED", raising=False)
    assert gemini_repair.config_for({"owner_id": "u"}) is None
    monkeypatch.setenv("GEMINI_REPAIR_ENABLED", "1")
    monkeypatch.setenv("GEMINI_REPAIR_DAILY_CALLS", "5")
    assert gemini_repair.config_for({"owner_id": "u"}) == gemini_repair.Config("u", 5)
    monkeypatch.setattr(gemini, "gemini_keys", lambda: [])
    assert gemini_repair.config_for({"owner_id": "u"}) is None


def test_scripts_leave_the_repair_reserve_until_late_in_the_quota_day(monkeypatch):
    from services import gemini_repair
    first, other = gemini_repair.REVIEW_MODELS[0], "other-model"
    monkeypatch.setenv("GEMINI_REPAIR_ENABLED", "1")
    monkeypatch.setenv("GEMINI_REPAIR_RESERVE", "2")

    class Clock(datetime):
        hour_utc = 12

        @classmethod
        def utcnow(cls):
            return datetime(2026, 11, 21, cls.hour_utc)

    monkeypatch.setattr(gemini_repair, "datetime", Clock)
    assert gemini_repair.script_cap({}, "kid", first) == 18
    assert gemini_repair.script_cap({}, "kid", other) == 20          # only the repair's first model is held
    used = {"repair:" + gemini_repair._field("kid", first): 1}
    assert gemini_repair.script_cap(used, "kid", first) == 19        # what repair used comes off the hold
    Clock.hour_utc = 5                                                # 21:00 Pacific quota time → released
    assert gemini_repair.script_cap({}, "kid", first) == 20
    monkeypatch.delenv("GEMINI_REPAIR_ENABLED")
    Clock.hour_utc = 12
    assert gemini_repair.script_cap({}, "kid", first) == 20


def test_director_applies_the_script_cap():
    import inspect
    from services import director
    assert "script_cap(used, kid, m)" in inspect.getsource(director._gemini)


def test_reserve_counts_in_the_shared_ledger_and_stops_at_both_caps(ledger):
    from services import gemini_repair
    cfg = gemini_repair.Config("u", 3)
    m = gemini_repair.REVIEW_MODELS[0]
    async def five():
        return await asyncio.gather(*(gemini_repair._reserve(cfg, "kid", m) for _ in range(5)))

    got = asyncio.run(five())
    assert sum(got) == 3                                              # the repair's own daily cap
    f = gemini_repair._field("kid", m)
    assert day(ledger)[f] == 3 and day(ledger)["repair:" + f] == 3   # the director sees repair's use
    day(ledger)["repair_total"] = 0
    day(ledger)[f] = 20                                               # Google's per-model limit reached
    assert not asyncio.run(gemini_repair._reserve(cfg, "kid", m))
    day(ledger)[f] = 5
    assert asyncio.run(gemini_repair._reserve(cfg, "kid", m))
    asyncio.run(gemini_repair._refused("kid", m, daily=True))        # refused by Google: refunded, model used up
    assert day(ledger)["repair_total"] == 0 and day(ledger)[f] == 20 and day(ledger)["repair:" + f] == 3


def test_parse_review_keeps_only_requested_scenes():
    from services.gemini_repair import parse_review
    raw = json.dumps({"scenes": [{"scene": 2, "problem": "extra man", "instruction": " remove him ",
                                  "visual": "Medium shot of Rama", "crowd": False},
                                 {"scene": 3, "instruction": "x"}, {"scene": "2", "instruction": "y"},
                                 {"scene": 2}]})
    notes = parse_review(raw, [{"scene": 2}])
    assert list(notes) == [1] and notes[1]["instruction"] == "remove him" and notes[1]["crowd"] is False


def _client_with(monkeypatch, module, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient",
                        lambda *a, **k: real(*a, **k, transport=httpx.MockTransport(handler)))


def test_review_sends_flagged_segments_and_stills_and_moves_on_after_a_daily_refusal(ledger, monkeypatch, tmp_path):
    from services import gemini_repair
    video = tmp_path / "final.mp4"
    video.write_bytes(b"video")
    first, second = gemini_repair.REVIEW_MODELS[0], "second-model"
    monkeypatch.setattr(gemini_repair, "REVIEW_MODELS", [first, second])
    seen = []

    def handler(req):
        path = req.url.path
        assert req.url.host == "generativelanguage.googleapis.com"
        if path.endswith("/upload/v1beta/files"):
            return httpx.Response(200, headers={"x-goog-upload-url": "https://generativelanguage.googleapis.com/up/1"})
        if path == "/up/1":
            return httpx.Response(200, json={"file": {"name": "files/abc", "uri": "U", "state": "PROCESSING"}})
        if path.endswith("/files/abc") and req.method == "GET":
            return httpx.Response(200, json={"state": "ACTIVE"})
        if path.endswith("/files/abc") and req.method == "DELETE":
            seen.append("deleted")
            return httpx.Response(200, json={})
        model = path.rsplit("/", 1)[1].split(":")[0]
        seen.append(model)
        if model == first:
            return httpx.Response(429, text='{"error": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}')
        parts = json.loads(req.content)["contents"][0]["parts"]
        clip = next(p for p in parts if "fileData" in p)
        assert clip["fileData"]["fileUri"] == "U" and clip["videoMetadata"] == {"startOffset": "9.5s", "endOffset": "17.5s"}
        assert any("inlineData" in p for p in parts)
        assert "https://drive/link" in parts[-1]["text"]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": '{"scenes":[{"scene":2,"instruction":"remove the extra man","visual":"Wide shot of Rama"}]}'}]}}]})

    _client_with(monkeypatch, gemini_repair, handler)
    cfg = gemini_repair.Config("u", 6)
    notes, model = asyncio.run(gemini_repair.review(
        cfg, video, [{"scene": 2, "start_seconds": 10, "end_seconds": 17}], {2: b"jpg"}, "T", "painterly", "https://drive/link"))
    assert model == second and notes[1]["instruction"] == "remove the extra man"
    assert seen == [first, second, "deleted"]
    f1 = gemini_repair._field(gemini_repair._kid("k1"), first)
    assert day(ledger)[f1] == 20 and day(ledger)["repair:" + f1] == 0   # refused: marked used up, not charged
    assert day(ledger)["repair_total"] == 1


def test_still_edit_without_image_quota_returns_nothing_and_costs_no_budget(ledger, monkeypatch, tmp_path):
    from PIL import Image
    from services import gemini_repair
    frame = tmp_path / "f.png"
    Image.new("RGB", (64, 36)).save(frame)
    calls = []

    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(429, text="GenerateRequestsPerDayPerProjectPerModel-FreeTier")

    _client_with(monkeypatch, gemini_repair, handler)
    cfg = gemini_repair.Config("u", 6)
    assert asyncio.run(gemini_repair.edit_still(cfg, frame, "fix", tmp_path / "o.png")) == ""
    assert len(calls) == len(gemini_repair.IMAGE_MODELS) * 2 and day(ledger)["repair_total"] == 0
    assert asyncio.run(gemini_repair.edit_still(cfg, frame, "fix", tmp_path / "o.png")) == ""
    assert len(calls) == len(gemini_repair.IMAGE_MODELS) * 2  # used up today: no further request


def test_still_edit_is_fitted_to_the_frame_size(ledger, monkeypatch, tmp_path):
    import base64
    from io import BytesIO
    from PIL import Image
    from services import gemini_repair
    frame = tmp_path / "f.png"
    Image.new("RGB", (64, 36)).save(frame)
    buf = BytesIO()
    Image.new("RGB", (100, 100), "red").save(buf, "PNG")
    data = base64.b64encode(buf.getvalue()).decode()
    _client_with(monkeypatch, gemini_repair, lambda req: httpx.Response(200, json={"candidates": [{"content": {
        "parts": [{"inlineData": {"mimeType": "image/png", "data": data}}]}}]}))
    out = tmp_path / "o.png"
    model = asyncio.run(gemini_repair.edit_still(gemini_repair.Config("u", 6), frame, "fix", out))
    assert model == gemini_repair.IMAGE_MODELS[0] and Image.open(out).size == (64, 36)


STORY = {"_id": "s", "title_english": "T", "characters": [{"id": "rama", "name": "Rama"}, {"id": "ravana", "name": "Ravana"}],
         "script": {"chunks": [{"cast": ["rama"], "image_prompt": "Medium shot of Rama standing", "video_prompt": "Rama walks"},
                               {"cast": ["rama"], "image_prompt": "Wide shot of Rama", "video_prompt": "Rama turns"}]},
         "media": {"final": "/f.mp4"}}


def _setup_try(monkeypatch, tmp_path, notes, still_model=""):
    import copy
    import pipeline
    from services import gemini_repair, vision_qc
    story = copy.deepcopy(STORY)
    (tmp_path / "final").mkdir()
    (tmp_path / "final" / "s.mp4").write_bytes(b"v")
    (tmp_path / "frames" / "s").mkdir(parents=True)
    from PIL import Image
    for i in (0, 1):
        Image.new("RGB", (64, 36)).save(tmp_path / "frames" / "s" / f"{i:02d}.png")
    monkeypatch.setattr(pipeline, "MEDIA_ROOT", tmp_path)
    monkeypatch.setenv("GEMINI_REPAIR_ENABLED", "1")
    monkeypatch.setattr(gemini_repair, "config_for", lambda s: gemini_repair.Config("u", 6))
    monkeypatch.setattr(gemini_repair, "budget_left", AsyncMock(return_value=True))
    monkeypatch.setattr(gemini_repair, "drive_link", AsyncMock(return_value="https://drive/x"))
    monkeypatch.setattr(gemini_repair, "drive_delete", AsyncMock(return_value=True))
    monkeypatch.setattr(gemini_repair, "review", AsyncMock(return_value=(notes, "gemini-flash-latest")))
    monkeypatch.setattr(gemini_repair, "edit_still", AsyncMock(return_value=still_model))
    monkeypatch.setattr(vision_qc, "enabled", lambda: True)
    monkeypatch.setattr(pipeline, "_load_channel", AsyncMock(return_value={}))
    monkeypatch.setattr(pipeline.render_opts, "resolve", lambda s, c: {"aspect": "16:9"})
    monkeypatch.setattr(pipeline.render_opts, "art_style", lambda s, c: "painterly")
    monkeypatch.setattr(pipeline, "_gemini_repair_scenes", lambda *a, **k: [
        {"scene": 1, "start_seconds": 0, "end_seconds": 5}, {"scene": 2, "start_seconds": 5, "end_seconds": 9}])
    writes = []
    monkeypatch.setattr(pipeline, "db", SimpleNamespace(stories=SimpleNamespace(
        update_one=AsyncMock(side_effect=lambda q, u: writes.append(u["$set"])))))
    return pipeline, story, writes


def note(**kw):
    return {"problem": "extra figure", "instruction": "remove the extra man", "visual": "", "motion": "", "crowd": False, **kw}


def test_corrected_text_feeds_the_local_redraw_and_bad_text_is_refused(monkeypatch, tmp_path):
    notes = {0: note(visual="Medium shot of Rama standing alone at the river bank, bow in hand, dawn light"),
             1: note(visual="Wide shot of Rama facing Ravana across the battlefield at dusk")}   # Ravana not in cast
    pipeline, story, writes = _setup_try(monkeypatch, tmp_path, notes)
    done = asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(0, "visual"), (1, "visual")], set()))
    assert done == set()                                    # no image quota: both scenes stay with the local repair
    assert len(writes) == 1 and writes[0]["script.chunks.0.image_prompt"].startswith("Medium shot of Rama standing alone")
    assert writes[0]["script.chunks.0.before_gemini"]["image_prompt"] == "Medium shot of Rama standing"
    assert writes[0]["media.gemini_repair.0"]["drive_link"] == "https://drive/x"
    assert story["script"]["chunks"][1]["image_prompt"] == "Wide shot of Rama"


def test_motion_fault_gets_the_corrected_motion_text(monkeypatch, tmp_path):
    pipeline, story, writes = _setup_try(monkeypatch, tmp_path, {1: note(motion="Slow push in as Rama turns his head")})
    asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(1, "motion")], set()))
    assert writes[0]["script.chunks.1.video_prompt"] == "Slow push in as Rama turns his head"
    assert writes[0]["script.chunks.1.before_gemini"] == {"video_prompt": "Rama turns"}


def test_gemini_still_that_passes_qc_is_animated_locally_and_skips_the_local_redraw(monkeypatch, tmp_path):
    from services import vision_qc
    pipeline, story, writes = _setup_try(monkeypatch, tmp_path, {0: note()}, still_model="gemini-2.5-flash-image")

    async def edit(cfg, frame, instruction, out):
        from PIL import Image
        Image.new("RGB", (64, 36), "red").save(out)
        return "gemini-2.5-flash-image"

    from services import gemini_repair
    monkeypatch.setattr(gemini_repair, "edit_still", edit)
    monkeypatch.setattr(vision_qc, "frame_check", AsyncMock(return_value={"ok": True, "issues": []}))
    monkeypatch.setattr(pipeline, "_stage_gate", AsyncMock(return_value={"ok": True}))
    regen = AsyncMock()
    monkeypatch.setattr(pipeline, "regenerate_segment", regen)
    done = asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(0, "visual")], set()))
    assert done == {0}
    assert regen.await_args.kwargs == {"kind": "motion", "notes": "", "gate": False, "assemble": False}
    assert writes[0]["media.gemini_repair.0"]["applied"] == "gemini_still"
    from PIL import Image
    assert Image.open(tmp_path / "frames/s/00.png").getpixel((0, 0)) == (255, 0, 0)


def test_gemini_still_failing_qc_keeps_the_old_still(monkeypatch, tmp_path):
    from PIL import Image
    from services import gemini_repair, vision_qc
    pipeline, story, writes = _setup_try(monkeypatch, tmp_path, {0: note()})

    async def edit(cfg, frame, instruction, out):
        Image.new("RGB", (64, 36), "red").save(out)
        return "gemini-2.5-flash-image"

    monkeypatch.setattr(gemini_repair, "edit_still", edit)
    monkeypatch.setattr(vision_qc, "frame_check", AsyncMock(return_value={"ok": False, "issues": ["extra figure"]}))
    monkeypatch.setattr(pipeline, "_stage_gate", AsyncMock(return_value={"ok": True}))
    regen = AsyncMock()
    monkeypatch.setattr(pipeline, "regenerate_segment", regen)
    assert asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(0, "visual")], set())) == set()
    regen.assert_not_awaited()
    assert Image.open(tmp_path / "frames/s/00.png").getpixel((0, 0)) == (0, 0, 0)


def test_any_gemini_failure_leaves_the_local_repair_alone(monkeypatch, tmp_path):
    from services import gemini_repair
    pipeline, story, writes = _setup_try(monkeypatch, tmp_path, {})
    monkeypatch.setattr(gemini_repair, "review", AsyncMock(side_effect=RuntimeError("no quota")))
    assert asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(0, "visual")], set())) == set()
    assert writes == []
    monkeypatch.setattr(gemini_repair, "budget_left", AsyncMock(return_value=False))
    review = AsyncMock()
    monkeypatch.setattr(gemini_repair, "review", review)
    asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(0, "visual")], set()))
    review.assert_not_awaited()


def test_auto_repair_runs_gemini_first_then_local_for_the_rest_then_one_stitch_and_gate(monkeypatch, tmp_path):
    import pipeline
    story = {"_id": "story", "script": {"chunks": [{}, {}, {}]}, "media": {"image_edits": {"2": {}}, "auto_repairs": 1}}
    events = []

    async def gemini(current, setp, work, excluded):
        assert work == [(0, "visual"), (1, "motion")] and excluded == {2}
        events.append("gemini")
        return {0}

    async def local(story_id, index, setp, **kwargs):
        assert index == 1 and kwargs == {"kind": "motion", "notes": "", "gate": False, "fresh": False, "assemble": False}
        events.append("local")

    async def restitch(*args):
        events.append("restitch")
        return tmp_path / "final.mp4"

    async def gate(story_id, allow_repair):
        events.append("gate")
        return {"ok": True}

    monkeypatch.setenv("GEMINI_REPAIR_ENABLED", "1")
    monkeypatch.setattr(pipeline, "MEDIA_ROOT", tmp_path)
    monkeypatch.setattr(pipeline, "_load_story", AsyncMock(return_value=story))
    monkeypatch.setattr(pipeline, "_load_channel", AsyncMock(return_value={}))
    monkeypatch.setattr(pipeline, "_complete_fragments", AsyncMock(return_value=set()))
    monkeypatch.setattr(pipeline, "_try_gemini_repairs", gemini)
    monkeypatch.setattr(pipeline, "regenerate_segment", local)
    monkeypatch.setattr(pipeline, "_restitch", restitch)
    monkeypatch.setattr(pipeline, "set_story_async", AsyncMock())
    monkeypatch.setattr(pipeline.media, "ffprobe_duration", lambda path: 9)
    monkeypatch.setattr(pipeline, "quality_gate", gate)
    asyncio.run(pipeline.auto_repair("story", AsyncMock(), {"visual": [0, 2], "motion": [1]}))
    assert events == ["gemini", "local", "restitch", "gate"]


def test_disabled_gemini_repair_is_never_called(monkeypatch, tmp_path):
    import pipeline
    story = {"_id": "story", "script": {"chunks": [{}]}, "media": {"auto_repairs": 1}}
    monkeypatch.delenv("GEMINI_REPAIR_ENABLED", raising=False)
    gem = AsyncMock()
    monkeypatch.setattr(pipeline, "_try_gemini_repairs", gem)
    monkeypatch.setattr(pipeline, "_load_story", AsyncMock(return_value=story))
    monkeypatch.setattr(pipeline, "_load_channel", AsyncMock(return_value={}))
    monkeypatch.setattr(pipeline, "_complete_fragments", AsyncMock(return_value=set()))
    monkeypatch.setattr(pipeline, "regenerate_segment", AsyncMock())
    monkeypatch.setattr(pipeline, "_restitch", AsyncMock(return_value=tmp_path / "f.mp4"))
    monkeypatch.setattr(pipeline, "set_story_async", AsyncMock())
    monkeypatch.setattr(pipeline.media, "ffprobe_duration", lambda path: 9)
    monkeypatch.setattr(pipeline, "quality_gate", AsyncMock(return_value={"ok": True}))
    asyncio.run(pipeline.auto_repair("story", AsyncMock(), {"visual": [0]}))
    gem.assert_not_awaited()


def test_a_cast_name_inside_another_characters_name_is_not_an_outsider():
    from services import frame_text
    story = {"characters": [{"id": "md", "name": "Manasa Devi"}, {"id": "mdc", "name": "Child Manasa Devi"},
                            {"id": "cs", "name": "Chand Sadagar"}]}
    ch = {"cast": ["mdc", "cs"]}
    ok = "Wide shot of Child Manasa Devi floating upward in radiant light, while a single Chand Sadagar kneels below"
    assert frame_text.acceptable(story, ch, ok, False)
    assert not frame_text.acceptable(story, ch, ok + " as Manasa Devi watches", False)
    assert not frame_text.acceptable(story, ch, "Wide shot of Child Manasa Devi floating upward in light", False)


def test_drive_uses_its_dedicated_oauth_client_and_youtube_keeps_its_own(monkeypatch):
    from urllib.parse import parse_qs, urlparse
    from services import social
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "yt-id")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "yt-secret")
    monkeypatch.delenv("DRIVE_CLIENT_ID", raising=False)
    monkeypatch.delenv("DRIVE_CLIENT_SECRET", raising=False)
    assert social.drive_app({}) == ("yt-id", "yt-secret")             # no Drive client: YouTube's, as before
    monkeypatch.setenv("DRIVE_CLIENT_ID", "drive-id")
    monkeypatch.setenv("DRIVE_CLIENT_SECRET", "drive-secret")
    assert social.drive_app({}) == ("drive-id", "drive-secret")
    url = social.drive_auth_url("https://x/api/oauth/drive/callback", "st", {})
    assert parse_qs(urlparse(url).query)["client_id"] == ["drive-id"]
    assert social.drive_credentials("rt", {}).client_id == "drive-id"
    assert social.yt_app({}) == ("yt-id", "yt-secret")                # YouTube login untouched



def test_drive_copy_is_deleted_after_the_review_even_when_it_fails(monkeypatch, tmp_path):
    from services import gemini_repair
    pipeline, story, writes = _setup_try(monkeypatch, tmp_path, {})
    asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(0, "visual")], set()))
    gemini_repair.drive_delete.assert_awaited_once_with(gemini_repair.Config("u", 6), "https://drive/x")
    monkeypatch.setattr(gemini_repair, "drive_delete", AsyncMock(return_value=True))
    monkeypatch.setattr(gemini_repair, "review", AsyncMock(side_effect=RuntimeError("quota")))
    asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(0, "visual")], set()))
    gemini_repair.drive_delete.assert_awaited_once()
    monkeypatch.setattr(gemini_repair, "drive_link", AsyncMock(return_value=""))   # Drive not connected
    monkeypatch.setattr(gemini_repair, "drive_delete", AsyncMock())
    asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(0, "visual")], set()))
    gemini_repair.drive_delete.assert_not_awaited()



def test_out_of_date_final_is_reviewed_from_the_stills_without_drive(monkeypatch, tmp_path):
    from services import gemini_repair
    pipeline, story, writes = _setup_try(monkeypatch, tmp_path, {})
    story["media"]["final_stale"] = True
    seen = {}
    monkeypatch.setattr(pipeline, "_gemini_repair_scenes",
                        lambda story, work, edited, overlap, timed=True: seen.setdefault("timed", timed) is not None and [
                            {"scene": 1}, {"scene": 2}])
    asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(0, "visual"), (1, "visual")], set()))
    assert seen["timed"] is False
    gemini_repair.drive_link.assert_not_awaited()
    gemini_repair.drive_delete.assert_not_awaited()
    args = gemini_repair.review.await_args.args
    assert args[1] is None and set(args[3]) == {1, 2}                  # no video, both stills sent


def test_stills_only_review_sends_no_video(ledger, monkeypatch):
    from services import gemini_repair
    sent = {}

    def handler(req):
        assert "upload" not in req.url.path and "/files" not in req.url.path
        sent["parts"] = json.loads(req.content)["contents"][0]["parts"]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": '{"scenes":[{"scene":3,"instruction":"remove the extra man"}]}'}]}}]})

    _client_with(monkeypatch, gemini_repair, handler)
    notes, _ = asyncio.run(gemini_repair.review(gemini_repair.Config("u", 6), None, [{"scene": 3}], {3: b"jpg"},
                                                "T", "painterly", ""))
    assert notes[2]["instruction"] == "remove the extra man"
    assert not any("fileData" in p for p in sent["parts"]) and any("inlineData" in p for p in sent["parts"])
    assert "out of date" in sent["parts"][-1]["text"]



def test_an_overloaded_model_is_not_charged(ledger, monkeypatch):
    from services import gemini_repair
    monkeypatch.setattr(gemini_repair, "REVIEW_MODELS", [gemini_repair.REVIEW_MODELS[0], "second-model"])
    first = gemini_repair.REVIEW_MODELS[0]

    def handler(req):
        if first in req.url.path:
            return httpx.Response(503, text="high demand")
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"scenes":[]}'}]}}]})

    _client_with(monkeypatch, gemini_repair, handler)
    asyncio.run(gemini_repair.review(gemini_repair.Config("u", 6), None, [{"scene": 1}], {}, "T", "s", ""))
    assert day(ledger)["repair_total"] == 1
    assert day(ledger)["repair:" + gemini_repair._field(gemini_repair._kid("k1"), first)] == 0


def test_a_bare_list_answer_or_junk_rows_do_not_crash_the_review():
    # 2026-11-21: Gemini answered with the bare list → AttributeError 'list' object has no attribute 'get'
    from services.gemini_repair import parse_review
    scenes = [{"scene": 1}, {"scene": 2}]
    assert parse_review('[{"scene": 2, "instruction": "remove him"}]', scenes)[1]["instruction"] == "remove him"
    assert parse_review('{"scenes": [["x"], "y", {"scene": 1, "visual": "Wide shot"}]}', scenes) == {
        0: {"problem": "", "instruction": "", "visual": "Wide shot", "motion": "", "crowd": False}}
    assert parse_review('{"scenes": "none"}', scenes) == {} and parse_review('[1, 2]', scenes) == {}


def test_a_key_whose_video_upload_fails_hands_over_to_the_next_key(ledger, monkeypatch, tmp_path):
    # 2026-11-21: key #1's project is suspended — its upload error ended the whole review, keys 2..n never tried
    from services import gemini, gemini_repair
    video = tmp_path / "final.mp4"
    video.write_bytes(b"video")
    first = gemini_repair.REVIEW_MODELS[0]

    def handler(req):
        key, path = req.headers.get("x-goog-api-key"), req.url.path
        if path.endswith("/upload/v1beta/files"):
            if key == "k1":
                return httpx.Response(403, text="Consumer has been suspended")
            return httpx.Response(200, headers={"x-goog-upload-url": "https://generativelanguage.googleapis.com/up/2"})
        if path == "/up/2":
            return httpx.Response(200, json={"file": {"name": "files/b", "uri": "U2", "state": "ACTIVE"}})
        if path.endswith("/files/b"):
            return httpx.Response(200, json={"state": "ACTIVE"})
        assert key == "k2"
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": '{"scenes":[{"scene":1,"instruction":"fix"}]}'}]}}]})

    _client_with(monkeypatch, gemini_repair, handler)
    notes, model = asyncio.run(gemini_repair.review(gemini_repair.Config("u", 6), video,
                                                    [{"scene": 1, "start_seconds": 0, "end_seconds": 4}], {}, "T", "s", ""))
    assert notes[0]["instruction"] == "fix" and model == first
    assert gemini._SPENT.get("k1") == "forever"                                   # a suspended key is set aside
    assert day(ledger)["repair:" + gemini_repair._field(gemini_repair._kid("k1"), first)] == 0   # and not charged
    assert day(ledger)["repair_total"] == 1


def test_a_second_round_keeps_the_original_text_not_round_ones_gemini_text(monkeypatch, tmp_path):
    notes = {0: note(visual="Medium shot of Rama standing alone at the river bank, bow in hand, dawn light")}
    pipeline, story, writes = _setup_try(monkeypatch, tmp_path, notes)
    story["script"]["chunks"][0].update(image_prompt="Medium shot of Rama by the river (round 1 Gemini text)",
                                        before_gemini={"video_prompt": "Rama walks"})   # an earlier motion round
    asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(0, "visual")], set()))
    kept = writes[0]["script.chunks.0.before_gemini"]
    assert kept["video_prompt"] == "Rama walks"                                    # the earlier original wins
    assert kept["image_prompt"] == "Medium shot of Rama by the river (round 1 Gemini text)"  # first time this field


def test_a_second_motion_round_keeps_the_original_motion_text(monkeypatch, tmp_path):
    pipeline, story, writes = _setup_try(monkeypatch, tmp_path, {1: note(motion="Slow push in as Rama turns his head")})
    story["script"]["chunks"][1]["before_gemini"] = {"video_prompt": "Rama turns (original)"}
    asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(1, "motion")], set()))
    assert writes[0]["script.chunks.1.before_gemini"] == {"video_prompt": "Rama turns (original)"}


def test_finished_video_audit_drives_paid_image_and_local_motion(monkeypatch, tmp_path):
    from PIL import Image
    from services import gemini_repair, vision_qc
    pipeline, story, writes = _setup_try(monkeypatch, tmp_path, {})
    monkeypatch.setenv("GEMINI_PAID_STILL_REPAIR", "1")
    story["media"]["quality"] = {"audit_issues": [
        {"where": "still", "scene": 1, "seen": "three arms", "fix": "Restore the fourth arm and conch."}]}
    source = tmp_path / "corrected.png"
    Image.new("RGB", (64, 36), "blue").save(source)

    async def edit(edits):
        assert len(edits) == 1 and "fourth arm and conch" in edits[0]["instruction"]
        assert edits[0]["scene"] == 1
        return {0: source}

    monkeypatch.setattr(gemini_repair, "edit_stills", edit)
    monkeypatch.setattr(vision_qc, "frame_check", AsyncMock(return_value={"ok": True}))
    monkeypatch.setattr(pipeline, "_stage_gate", AsyncMock(return_value={"ok": True}))
    regen = AsyncMock()
    monkeypatch.setattr(pipeline, "regenerate_segment", regen)
    assert asyncio.run(pipeline._try_gemini_repairs(story, AsyncMock(), [(0, "visual")], set())) == {0}
    assert regen.await_args.kwargs["payload"] == {"local_animation": True}
    assert writes[-1]["media.gemini_repair.0"]["applied"] == "gemini_still"
