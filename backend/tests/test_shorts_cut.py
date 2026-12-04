"""Shorts cut from uploaded videos (services/shorts_cut) and the thumbnail choices (pipeline.thumb_scene,
media.thumb_words) — owner 2026-11-21."""
from datetime import datetime

from services import shorts_cut as sc


def _story(lines, beats=None, emotions=None):
    beats = beats or [""] * len(lines)
    emotions = emotions or [""] * len(lines)
    return {"_id": "s", "script": {"chunks": [{"voiceover": v, "beat": b, "emotion": e}
                                              for v, b, e in zip(lines, beats, emotions)]}}


def test_timeline_matches_the_dissolve_arithmetic():
    tl = sc.timeline({}, {0: 10.0, 1: 8.0, 2: 12.0}, 0.5)
    assert [x["start"] for x in tl] == [0.0, 9.5, 17.0]
    assert [x["end"] for x in tl] == [10.0, 17.5, 29.0]
    assert sc.timeline({}, {0: 10.0, 2: 6.0}, 0.0)[1]["start"] == 10.0     # excluded scene 1 simply absent
    assert sc.timeline({}, {0: 3.0, 1: 3.0}, 2.0)[0]["t"] == 1.0           # overlap capped at a third of the shortest


def test_windows_end_on_a_finished_sentence_and_prefer_a_hook():
    lines = ["क्या आप जानते हैं यह रहस्य?", "वह आगे बढ़ा", "और फिर", "सब बदल गया।", "अंत हुआ।", "नया दिन।"]
    s = _story(lines, beats=["hook", "", "", "", "", ""])
    tl = sc.timeline(s, {i: 10.0 for i in range(6)}, 0.0)
    cands = sc.windows(s, tl)
    assert cands and all(s["script"]["chunks"][c["scenes"][-1]]["voiceover"].endswith(("।", "?")) for c in cands)
    assert all(sc.MIN_S <= c["length"] <= sc.MAX_S for c in cands)
    best = sc.choose(cands, 1)[0]
    assert best["scenes"][0] == 0                                           # the question + hook opens


def test_choose_never_reuses_a_scene_and_returns_video_order():
    cands = [{"scenes": [0, 1, 2], "start": 0, "score": 5}, {"scenes": [2, 3], "start": 20, "score": 9},
             {"scenes": [4, 5], "start": 40, "score": 4}, {"scenes": [0, 1], "start": 0, "score": 3}]
    got = sc.choose(cands, 3)
    assert [c["scenes"] for c in got] == [[0, 1], [2, 3], [4, 5]]


def test_upload_slots(monkeypatch):
    monkeypatch.setenv("SHORTS_SLOTS", "12:30,20:30")
    at = lambda h, m: datetime(2026, 11, 21, h, m, tzinfo=sc.IST)
    assert sc._due_slot(at(12, 40), 0)
    assert not sc._due_slot(at(12, 40), 1)        # the first slot already had its Short
    assert not sc._due_slot(at(15, 0), 0)         # between slots
    assert sc._due_slot(at(20, 31), 1)
    assert not sc._due_slot(at(20, 31), 2)
    assert not sc._due_slot(at(20, 50), 1, in_slot=1)   # this slot already had its Short


def test_next_short_rotates_across_videos():
    vids = [{"_id": "old", "media": {"shorts_cut": [{"n": 1, "status": "uploaded"}, {"n": 2, "status": "ready"}]}},
            {"_id": "new", "media": {"shorts_cut": [{"n": 1, "status": "ready"}, {"n": 2, "status": "ready"}]}},
            {"_id": "none", "media": {"shorts_cut": [{"n": 1, "status": "failed"}]}}]
    assert sc.next_short(vids) == ("new", 1)      # fewest uploaded first
    vids[1]["media"]["shorts_cut"][0]["status"] = "uploaded"
    assert sc.next_short(vids) == ("new", 2)      # tie on uploads: the newer video
    assert sc.next_short([vids[2]]) is None


def test_fallback_headline_is_a_question_or_a_real_sentence():
    s = _story(["अरे! भाग कहाँ रहे हो?", "वह चला गया।"])
    assert sc.fallback_copy(s, {"scenes": [0, 1]})["headline"] == "भाग कहाँ रहे हो?"
    s = _story(["अरे! वह योद्धा अंधेरी गुफा में सो रहा था।"])
    assert sc.fallback_copy(s, {"scenes": [0]})["headline"].startswith("वह योद्धा")


def test_thumbnail_scene_prefers_an_emotional_close_up_that_passed_qc(tmp_path, monkeypatch):
    import pipeline
    monkeypatch.setattr(pipeline, "MEDIA_ROOT", tmp_path)
    (tmp_path / "frames" / "s").mkdir(parents=True)
    for i in range(4):
        (tmp_path / "frames" / "s" / f"{i:02d}.png").write_bytes(b"x")
    story = {"_id": "s", "characters": [{"id": "krishna"}], "script": {"chunks": [
        {"image_prompt": "Wide shot of the palace", "cast": ["krishna"]},
        {"image_prompt": "Close-up of Krishna, eyes blazing", "emotion": "anger", "beat": "climax", "cast": ["krishna"]},
        {"image_prompt": "Close-up of Krishna in terror", "emotion": "fear", "beat": "twist", "cast": ["krishna"]},
        {"image_prompt": "Medium shot of a crowd", "crowd": True}]},
        "media": {"frame_qc": {"1": {"ok": False}}}}
    assert pipeline.thumb_scene(story) == 2       # scene 2 failed character QC


def test_thumb_words_are_short():
    from services import media
    assert media.thumb_words('राजा ययाति का श्राप: क्या एक पिता "अपने" बेटे') == "राजा ययाति का श्राप: क्या"
