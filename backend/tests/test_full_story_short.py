import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from services import full_story_short as short


@pytest.mark.parametrize(("seconds", "expected"), [
    (179.9, "short"), (180, "short"), (270, "short"), (270.001, "video"), (330, "video"),
    (600, "video"), (600.001, "over_limit"),
])
def test_duration_boundaries(seconds, expected):
    assert short.release_kind(seconds) == expected


def reviewed(kind="short"):
    master = "/api/media/final/story.mp4?v=7"
    edition = {"version": short.EDITION_VERSION, "source_seconds": 249.2, "kind": kind, "source": master, "file": "/api/media/full_story_shorts/story/version.mp4"
               if kind == "short" else master}
    return {"_id": "story", "status": "in_review", "channel_id": short.CHANNEL_ID,
            "media": {"final": master, "aspect": "16:9", "quality": {"ok": True, "final": master},
                      "review_edition": edition}}


def test_approval_binds_vertical_release_and_fails_closed(tmp_path):
    story = reviewed()
    media = story["media"]
    file = media["review_edition"]["file"]
    with pytest.raises(ValueError, match="review the current release"):
        asyncio.run(short.approval_edition(story, "old-short.mp4"))
    media["approved_edition"] = asyncio.run(short.approval_edition(story, file))
    master = tmp_path / "final" / "story.mp4"
    master.parent.mkdir()
    master.touch()
    with pytest.raises(RuntimeError, match="missing"):
        short.publish_asset(story, tmp_path)
    vertical = tmp_path / "full_story_shorts/story/version.mp4"
    vertical.parent.mkdir(parents=True)
    vertical.touch()
    assert short.publish_asset(story, tmp_path) == (vertical, file, "9:16")
    media["final"] += "2"
    with pytest.raises(RuntimeError, match="current master"):
        short.publish_asset(story, tmp_path)


def test_stale_rebuilt_already_uploaded_and_overlong_cannot_be_approved():
    for change in ("stale", "rebuild", "posted", "over_limit"):
        story = reviewed(change if change == "over_limit" else "short")
        if change == "stale":
            story["media"]["final_stale"] = True
        if change == "rebuild":
            story["media"]["final"] += "2"
        if change == "posted":
            story["publish_by"] = {"publisher": {"youtube": {"video_id": "yt"}}}
        with pytest.raises(ValueError):
            asyncio.run(short.approval_edition(story, story["media"]["review_edition"]["file"]))


def test_legacy_paths_and_unprepared_release(monkeypatch):
    story = reviewed()
    media = story["media"]
    del media["review_edition"]
    monkeypatch.setattr(short, "enabled", AsyncMock(return_value=True))
    with pytest.raises(ValueError, match="waiting"):
        asyncio.run(short.approval_edition(story, media["final"]))
    for key, value in (("teaser_of", "original"), ("channel_id", "other")):
        assert asyncio.run(short.approval_edition({**story, key: value}, "")) is None
    monkeypatch.setattr(short, "enabled", AsyncMock(return_value=False))
    assert asyncio.run(short.approval_edition(story, media["final"])) is None
    assert short.publish_asset(story, Path("/media")) == (Path("/media/final/story.mp4"), media["final"], "16:9")


@pytest.mark.parametrize("kind", ["short", "video"])
def test_regular_video_approval(kind):
    story = reviewed(kind)
    media = story["media"]
    media["approved_edition"] = asyncio.run(short.approval_edition(story, media["final"]))
    assert short.publish_asset(story, Path("/media")) == (Path("/media/final/story.mp4"), media["final"], "16:9")


def test_preparation_then_publish_uses_only_the_short(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import db
    import tasks
    from services import ocr, social
    from services.story_lock import mutation_lock

    story = reviewed()
    del story["media"]["review_edition"]
    story["publish_by"] = {}
    stories = SimpleNamespace(find_one=AsyncMock(return_value=story), update_one=AsyncMock())
    fake_db = SimpleNamespace(stories=stories, channels=SimpleNamespace(find_one=AsyncMock(return_value={})))
    monkeypatch.setattr(db, "db", fake_db)
    monkeypatch.setattr(ocr, "MEDIA_ROOT", tmp_path)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(short, "enabled", AsyncMock(return_value=True))
    monkeypatch.setattr(short, "probe", lambda path: (249.2, {}, {}))

    def encode(src, dst):
        assert src == tmp_path / "final/story.mp4"
        dst.parent.mkdir(parents=True)
        dst.touch()
        return {"kind": "short", "source_seconds": 249.2, "duration_sec": 179, "speed": 249.2 / 179}

    monkeypatch.setattr(short, "render", encode)
    with mutation_lock("story"):
        asyncio.run(short.prepare({"ref_id": "story"}, AsyncMock()))
    edition = stories.update_one.await_args.args[1]["$set"]["media.review_edition"]
    story["media"]["review_edition"] = edition
    story["media"]["approved_edition"] = asyncio.run(short.approval_edition(story, edition["file"]))
    story["status"] = "approved"
    story["channel_id"] = short.CHANNEL_ID
    uploads = []

    def upload(path, *args, shorts):
        uploads.append((path, shorts))
        return {"video_id": "pilot-test"}

    monkeypatch.setattr(social, "cred_status", lambda: {"youtube": True})
    monkeypatch.setattr(social, "yt_upload", upload)
    job = {"ref_id": "story", "payload": {"platform": "youtube", "publisher_id": "channel-owner"}}
    asyncio.run(tasks.run_publish_job(job, AsyncMock()))
    assert uploads == [(tmp_path / edition["file"].removeprefix("/api/media/"), True)]
    story["publish_by"]["channel-owner"] = {"youtube": {"video_id": "pilot-test"}}
    with pytest.raises(RuntimeError, match="already published"):
        asyncio.run(tasks.run_publish_job(job, AsyncMock()))
    assert len(uploads) == 1


def test_old_speed_policy_requires_fresh_preparation():
    story = reviewed()
    del story["media"]["review_edition"]["version"]
    with pytest.raises(ValueError, match="waiting"):
        asyncio.run(short.approval_edition(story, story["media"]["review_edition"]["file"]))


@pytest.mark.parametrize("choice", ["video", "short"])
def test_review_approves_only_owner_choice(monkeypatch, choice):
    from types import SimpleNamespace
    import routes

    story = reviewed()
    story["owner_id"] = "owner"
    edition = story["media"]["review_edition"]
    viewed = edition["source" if choice == "video" else "file"]
    body = routes.ReviewBody(action="approve", viewed_file=viewed)
    monkeypatch.setattr(routes, "_owned_story", AsyncMock(return_value=story))
    monkeypatch.setattr(routes, "get_story", AsyncMock(return_value={}))
    update = AsyncMock(return_value=SimpleNamespace(matched_count=1))
    monkeypatch.setattr(routes, "db", SimpleNamespace(stories=SimpleNamespace(update_one=update),
                                                     jobs=SimpleNamespace(count_documents=AsyncMock(return_value=0))))
    monkeypatch.setattr(routes, "_current_user", AsyncMock(return_value={"user_id": "other"}))
    with pytest.raises(routes.HTTPException) as forbidden:
        asyncio.run(routes.review("story", body, None))
    assert forbidden.value.status_code == 403
    update.assert_not_awaited()
    monkeypatch.setattr(routes, "_current_user", AsyncMock(return_value={"user_id": "owner"}))
    asyncio.run(routes.review("story", body, None))
    predicate, change = update.await_args.args
    assert predicate["media.review_edition"] == edition
    assert predicate["media.approved_edition"] == {"$exists": False}
    selected = change["$set"]["media.approved_edition"]
    assert (selected["kind"], selected["file"]) == (choice, viewed)
    story["media"]["approved_edition"] = selected
    with pytest.raises(ValueError, match="already been approved"):
        asyncio.run(short.approval_edition(story, edition["file"]))


def test_condensed_options_protect_story_beats_and_grouped_shots():
    from services.short_condense import edit_options
    chunks = [{"beat": beat, "voiceover": f"Sentence {i}."} for i, beat in enumerate(
        ["hook", "story", "story", "story", "climax", "story", "story", "story", "lesson", "lesson"])]
    chunks[2]["group"] = chunks[3]["group"] = 1
    chunks[5]["verse"] = True
    timeline = [{"i": i, "start": 25 * i} for i in range(len(chunks))]
    options = edit_options(chunks, timeline, 290)
    ids = [{c["scene"] for c in option} for option in options]
    assert {3, 4} in ids and {7} in ids
    assert all(not group.intersection({1, 2, 5, 6, 9, 10}) for group in ids)
    assert all(({3, 4} <= group or not {3, 4} & group) and len(group) <= 3 for group in ids)
    assert not edit_options(chunks, timeline, 600)


def test_condensed_short_and_master_have_separate_publish_timelines():
    story = reviewed()
    edition = story["media"]["review_edition"]
    edition.update({"source_seconds": 301, "kept_seconds": 261, "duration_sec": 179,
                    "speed": 261 / 179, "omitted": [{"scene": 5, "start": 40, "end": 80, "line": "Aside."}]})
    regular = asyncio.run(short.approval_edition(story, story["media"]["final"]))
    assert regular["duration_sec"] == 301 and "omitted" not in regular
    assert asyncio.run(short.approval_edition(story, edition["file"]))["omitted"] == edition["omitted"]


def test_existing_full_length_shorts_are_kept():
    assert short.current_edition({"version": 2, "kind": "short"})
    assert not short.current_edition({"version": 2, "kind": "video"})


def test_condensed_caption_tracks_drop_removed_lines_and_retime_the_rest(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from services import subtitles, media
    story = {"_id": "s", "channel_id": short.CHANNEL_ID, "render": {"transition": "cut"},
             "script": {"chunks": [{"voiceover": str(i)} for i in range(4)]},
             "media": {"approved_edition": {"speed": 1.5, "omitted": [
                 {"scene": 2, "start": 9, "end": 18}, {"scene": 3, "start": 18, "end": 27}]}}}
    clips = tmp_path / "clips/s"
    clips.mkdir(parents=True)
    for i in range(4):
        (clips / f"{i:02d}.mp4").touch()
    monkeypatch.setattr(subtitles, "MEDIA_ROOT", tmp_path)
    monkeypatch.setattr(subtitles, "db", SimpleNamespace(channels=SimpleNamespace(find_one=AsyncMock(return_value={}))))
    monkeypatch.setattr(media, "ffprobe_duration", lambda path: 9)
    rows = asyncio.run(subtitles.scene_layout(story))
    assert [(r["text"], r["start"], r["end"]) for r in rows] == [("0", 0, 6), ("3", 6, 12)]


def test_long_master_only_renders_editor_selected_version(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import db
    from services import ocr, short_condense
    story = reviewed()
    del story["media"]["review_edition"]
    cuts = [{"scene": 5, "start": 48, "end": 68, "line": "Detail."}]
    fake_db = SimpleNamespace(stories=SimpleNamespace(find_one=AsyncMock(return_value=story), update_one=AsyncMock()),
                              channels=SimpleNamespace(find_one=AsyncMock(return_value={})))
    monkeypatch.setattr(db, "db", fake_db)
    monkeypatch.setattr(ocr, "MEDIA_ROOT", tmp_path)
    monkeypatch.setattr(short, "enabled", AsyncMock(return_value=True))
    monkeypatch.setattr(short, "probe", lambda path: (285, {}, {}))
    monkeypatch.setattr(short_condense, "plan", AsyncMock(return_value=cuts))
    def render_selected(source, dest, seconds, omitted, ending):
        assert source == tmp_path / "final/story.mp4" and seconds == 285 and omitted == cuts
        return {"kind": "short", "source_seconds": 285, "kept_seconds": 265, "speed": 265/179,
                "duration_sec": 179, "omitted": omitted}
    monkeypatch.setattr(short, "render_edition", render_selected)
    asyncio.run(short.prepare({"ref_id": "story"}, AsyncMock()))
    changes = fake_db.stories.update_one.await_args.args[1]["$set"]
    assert list(changes) == ["media.review_edition"]
    assert changes["media.review_edition"]["omitted"] == cuts
    monkeypatch.setattr(short_condense, "plan", AsyncMock(return_value=[]))
    asyncio.run(short.prepare({"ref_id": "story"}, AsyncMock()))
    result = fake_db.stories.update_one.await_args.args[1]["$set"]["media.review_edition"]
    assert result["kind"] == "video" and result["file"] == story["media"]["final"]


@pytest.mark.parametrize(("reply", "expected"), [({"omit": [3]}, [3]), ({"omit": [1]}, []),
                                                   ({"omit": [True]}, []), ({"omit": []}, [])])
def test_local_editor_returns_only_eligible_complete_scenes(tmp_path, monkeypatch, reply, expected):
    from services import llm, short_condense as sc
    chunks = [{"beat": "story", "voiceover": f"Sentence {i}."} for i in range(12)]
    timeline = [{"i": i, "start": i * 24} for i in range(12)]
    story = {"_id": "s", "script": {"chunks": chunks}}
    monkeypatch.setattr(sc, "read_timeline", lambda *args: timeline)
    monkeypatch.setattr(llm, "ollama_url", lambda: "local-test")
    monkeypatch.setattr(llm, "ask_json", AsyncMock(return_value=reply))
    cuts = asyncio.run(sc.plan(story, {}, tmp_path, 285))
    assert [cut["scene"] for cut in cuts] == expected
    if expected:
        assert cuts[0] == {"scene": 3, "start": 48, "end": 72, "line": "Sentence 2."}


def test_exact_adjacent_repeat_can_fit_without_an_editor(tmp_path, monkeypatch):
    from services import llm, short_condense as sc
    chunks = [{"beat": "story", "voiceover": f"Sentence {i}."} for i in range(12)]
    chunks[2]["voiceover"] = chunks[1]["voiceover"]
    timeline = [{"i": i, "start": i * 24} for i in range(12)]
    monkeypatch.setattr(sc, "read_timeline", lambda *args: timeline)
    monkeypatch.setattr(llm, "ollama_url", lambda: "")
    ask = AsyncMock()
    monkeypatch.setattr(llm, "ask_json", ask)
    result = asyncio.run(sc.plan({"_id": "s", "script": {"chunks": chunks}}, {}, tmp_path, 285))
    assert [c["scene"] for c in result] == [3]
    ask.assert_not_awaited()


def test_common_tagline_removed_before_spending_story_cut_budget(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import db
    from services import ocr, short_condense, short_ending
    story = reviewed()
    del story["media"]["review_edition"]
    fake = SimpleNamespace(stories=SimpleNamespace(find_one=AsyncMock(return_value=story), update_one=AsyncMock()))
    monkeypatch.setattr(db, "db", fake)
    monkeypatch.setattr(ocr, "MEDIA_ROOT", tmp_path)
    monkeypatch.setattr(short, "enabled", AsyncMock(return_value=True))
    monkeypatch.setattr(short, "probe", lambda path: (278, {}, {}))
    end = {"start": 264.4, "end": 274.8, "card_seconds": 3.2}
    monkeypatch.setattr(short_ending, "closing_edit", lambda *args: end)
    planner = AsyncMock()
    monkeypatch.setattr(short_condense, "plan", planner)
    def render_without_losing_story(source, dest, seconds, cuts, ending):
        assert cuts == [] and ending == end and seconds == 278
        return {"kind": "short", "source_seconds": 278, "duration_sec": 179, "subscribe_ending": ending}
    monkeypatch.setattr(short, "render_edition", render_without_losing_story)
    asyncio.run(short.prepare({"ref_id": "story"}, AsyncMock()))
    planner.assert_not_awaited()
    edition = fake.stories.update_one.await_args.args[1]["$set"]["media.review_edition"]
    assert edition["kind"] == "short" and edition["subscribe_ending"] == end


def test_ending_detection_preserves_unrecognized_story_tail(tmp_path, monkeypatch):
    from services import short_ending as e
    source = tmp_path / "final" / "story.mp4"
    cache = tmp_path / "tmp"
    cache.mkdir()
    (cache / "story-end-key.png").touch()
    def thumb(path, at):
        if path.suffix == ".png" or at > 96.8:
            return bytes([200] * 100)
        return bytes([110 if at > 86.7 else 10] * 100)
    monkeypatch.setattr(e, "_thumbnail", thumb)
    # Manifest and two distinct, stationary closing cards corroborate a missing tagline asset.
    result = e.closing_edit(source, 100, {"tagline": True, "outro_sec": 13.2})
    assert result["start"] == pytest.approx(86.88) and result["end"] == 96.8
    monkeypatch.setattr(e, "_thumbnail", lambda *args: bytes([15] * 100))
    assert e.closing_edit(source, 100, {"tagline": True, "outro_sec": 13.2}) is None


def test_spliced_subscribe_image_covers_the_entire_silent_ending(tmp_path):
    import subprocess
    from services.short_condense import splice

    src, out = tmp_path / "source.mp4", tmp_path / "short.mp4"
    ffmpeg = ["ffmpeg", "-v", "error", "-nostdin", "-y"]
    subprocess.run(ffmpeg + ["-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=8",
                             "-f", "lavfi", "-i", "sine=frequency=220:duration=8", "-threads", "1",
                             "-c:v", "libx264", "-c:a", "aac", str(src)], check=True)
    splice(src, out, 8, [], {"start": 3.4, "end": 4.8, "card_seconds": 3.2})
    duration, video, audio = short.probe(out)
    assert [duration, float(video["duration"]), float(audio["duration"])] == pytest.approx([6.6]*3, abs=.05)

    def frame(path, at):
        return subprocess.check_output(ffmpeg + ["-ss", str(at), "-i", str(path), "-frames:v", "1",
            "-vf", "scale=96:54,format=gray", "-threads", "1", "-f", "rawvideo", "-"])

    original = frame(src, 6.4)
    assert len(original) == 96 * 54
    for at in (3.5, 6.52):
        held = frame(out, at)
        assert len(held) == len(original)
        assert sum(abs(a-b) for a,b in zip(held, original)) / len(held) < 3
    pcm = subprocess.check_output(ffmpeg + ["-ss", "3.55", "-i", str(out), "-map", "0:a", "-f", "s16le", "-"])
    assert pcm and not any(pcm)


def test_endcard_always_uses_the_uncropped_foreground(tmp_path, monkeypatch):
    from unittest.mock import Mock
    monkeypatch.setattr(short, "probe", lambda path: (8.0, {"width": 320, "height": 180}, {}))
    monkeypatch.setattr(short, "framing_ranges", lambda path: [
        {"start": 0, "left": .45, "right": .55}, {"start": 7, "left": .44, "right": .6}])
    graph = Mock(side_effect=RuntimeError("layout captured"))
    monkeypatch.setattr(short, "framing_graph", graph)
    with pytest.raises(RuntimeError, match="layout captured"):
        short.render(tmp_path/"source.mp4", tmp_path/"out.mp4", end_card_seconds=3.2)
    ranges, speed, width = graph.call_args.args
    assert ranges == [{"start": 0, "left": .45, "right": .55}, {"start": 4.8, "left": 1, "right": 0}]
    assert speed == 1 and width == 320
