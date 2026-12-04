"""Regression tests for the failures of 2026-10-27/28 (owner: "ensure such things never happen in future").

Fixtures are the real Arjuna and Vishwamitra stories as they were when they failed. Portrait files are replaced by
temporary files so the tests run anywhere."""
import asyncio
import json
import time
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures"


def _story(name, tmp_path, drop_refs=()):
    s = json.loads((FIX / f"{name}.json").read_text())
    refs = {}
    for cid in s.get("library_refs") or {}:
        if cid in drop_refs:
            continue
        p = tmp_path / f"{cid}.png"
        p.write_bytes(b"x")
        refs[cid] = str(p)
    s["library_refs"] = refs
    return s


# ---- preflight: the render contract ----

def test_preflight_holds_arjuna_drawn_young(tmp_path):
    """Arjuna: the stage step crashed, the 48-year-old stage had no portrait and 23 scenes were cast young."""
    from services import preflight
    s = _story("arjuna_young_stage_bug", tmp_path)
    p = preflight.check(s, s["script"]["chunks"], {})
    text = " | ".join(p)
    assert "age variants error" in text
    assert "Arjuna (Ashvamedha campaign)" in text and "no portrait" in text
    assert "cast arjuna where the story has" in text


def test_preflight_passes_vishwamitra_long_id(tmp_path):
    """Vishwamitra: 'vishwamitra_middle_ascetic' (26 chars) must resolve in the stills request of part 2."""
    from services import preflight
    s = _story("vishwamitra_long_id", tmp_path)
    s["media"]["cast_build"] = {}
    assert preflight.check(s, s["script"]["chunks"], {}) == []


def test_preflight_flags_missing_portrait(tmp_path):
    from services import preflight
    s = _story("vishwamitra_long_id", tmp_path, drop_refs=("vasishta",))
    s["media"]["cast_build"] = {}
    p = preflight.check(s, s["script"]["chunks"], {})
    assert any("Vasishta" in x and "no portrait" in x for x in p)


def test_preflight_uses_the_fresh_cast_report(tmp_path):
    """A stale error in the stored report must not hold a story whose cast was just rebuilt cleanly."""
    from services import preflight
    s = _story("vishwamitra_long_id", tmp_path)
    s["media"]["cast_build"] = {"age_variants_error": "stale"}
    assert preflight.check(s, s["script"]["chunks"], {}, report={"built": []}) == []


# ---- the individual bugs ----

def test_stills_request_matches_full_long_id():
    from services import studio_local
    s = {"characters": [{"id": "vishwamitra_middle_ascetic", "name": "Vishwamitra in austerity", "description": "x"}]}
    key = studio_local._slug("vishwamitra_middle_ascetic", set())
    assert len(key) == 24
    assert "vishwamitra_middle_ascetic" in studio_local._aliases(key, "Vishwamitra in austerity", s)


def test_base_without_age_gets_a_stage():
    """Standard Arjuna has no 'NN years old': the stage must come from the words, never ''."""
    from services import life_stages
    from services.cast_design import age
    arjuna = {"id": "arjuna", "name": "Arjuna", "description": "Arjuna: human face, wheat-brown skin, young clean-shaven "
                                                                 "warrior prince with dark curly shoulder-length hair"}
    assert age(arjuna) is None
    st = life_stages.stage_of(age(arjuna) if age(arjuna) is not None else life_stages.implied_age(arjuna))
    assert st in life_stages.STAGES


def test_women_portrait_prompt_has_no_beard():
    from services import face_refs
    f = face_refs.portrait_prompt("BASE.", "f")
    assert "no beard" in f and "hair, beard, costume" not in f
    assert "hair, beard, costume" in face_refs.portrait_prompt("BASE.", "m")


def test_reference_faces_off_by_default():
    from services import face_refs
    assert face_refs.ENABLED is False


def test_armies_are_not_contrasted_as_people():
    from services import cast_design
    s = json.loads((FIX / "vishwamitra_long_id.json").read_text())
    by = {c["id"]: c for c in s["characters"]}
    assert not cast_design._human(by["royal_army"]) and not cast_design._human(by["defenders_army"])
    assert cast_design._human(by["vishwamitra"])


def test_paused_jobs_count_as_live_for_health():
    import health
    assert {"paused_owner", "held_series", "held"} <= set(health.LIVE_JOB_STATUSES)


def test_queued_stills_run_sees_another_runs_progress(tmp_path, monkeypatch):
    """A run waiting for the global stills lock is not stalled while another run makes progress."""
    from services import studio_local
    prog = tmp_path / "projects" / "storyforge_x" / "stills_v011" / "run_a" / "batch_r001" / "progress.json"
    prog.parent.mkdir(parents=True)
    prog.write_text("{}")
    monkeypatch.setattr(studio_local, "paths", lambda: (tmp_path, None, None))
    studio_local._BUSY[:] = [0.0, 0.0]
    assert abs(studio_local._stills_busy_mtime() - prog.stat().st_mtime) < 1
    assert time.time() - studio_local._stills_busy_mtime() < 60


def test_portrait_qc_flags_bearded_woman(tmp_path, monkeypatch):
    from services import portrait_qc
    monkeypatch.setattr(portrait_qc, "CACHE", tmp_path / "qc.json")

    async def fake(path):
        return {"ok": "bearded" not in Path(path).name, "why": "a woman drawn with a beard or moustache", "by": "test"}
    monkeypatch.setattr(portrait_qc, "_woman_ok", fake)
    good, bad = tmp_path / "queen.png", tmp_path / "queen_bearded.png"
    good.write_bytes(b"x")
    bad.write_bytes(b"x")
    s = {"_id": "t", "characters": [
        {"id": "a", "name": "Queen A", "description": "Female, 40 years old, a queen"},
        {"id": "b", "name": "Queen B", "description": "Female, 30 years old, a queen"},
        {"id": "k", "name": "King K", "description": "Male, 40 years old, bearded king"}],
         "library_refs": {"a": str(good), "b": str(bad), "k": str(bad)}}
    chunks = [{"cast": ["a", "b", "k"]}]
    out = asyncio.run(portrait_qc.problems(s, chunks))
    assert out == ["portrait of Queen B: a woman drawn with a beard or moustache"]


@pytest.mark.parametrize("name", ["arjuna_young_stage_bug", "vishwamitra_long_id"])
def test_fixture_casts_resolve_in_stills_request(name, tmp_path):
    """Every scene cast id of the real stories resolves to exactly one character in the stills request."""
    from services import preflight
    s = _story(name, tmp_path)
    s["media"]["cast_build"] = {}
    p = [x for x in preflight.check(s, s["script"]["chunks"], {}) if x.startswith("stills request")]
    assert p == []


def test_groups_never_count_as_duplicated():
    from services.cast_design import is_group
    assert is_group({"name": "Manipura soldiers"}) and is_group({"name": "Hastinapura court crowd"})
    assert not is_group({"name": "King Yudhishthira"}) and not is_group({"name": "Court Jester"})


def test_failed_still_text_is_rewritten_by_the_larger_model(monkeypatch):
    """A rebuild escalates: the review-driven rewrite uses frame_text.REPAIR_MODEL, the first pass the small one."""
    from services import frame_text, llm
    seen = []

    async def fake(system, prompt, session="", model="", retries=1, **kw):
        seen.append(model)
        return {"visual": "Arjuna and Babruvahana face each other.", "crowd": False}
    monkeypatch.setattr(llm, "ask_json", fake)

    async def no_batch(*a, **k):  # this test is about the local writer's model choice, not the Gemini batch
        return {}
    monkeypatch.setattr(frame_text, "_gemini_batch", no_batch)
    story = {"characters": [{"id": "a", "name": "Arjuna"}, {"id": "b", "name": "Babruvahana"}]}
    ch = {"cast": ["a", "b"], "visual": "Arjuna embraces Babruvahana", "shot": "medium"}
    asyncio.run(frame_text.apply(story, [dict(ch)], only={0}))
    asyncio.run(frame_text.apply(story, [dict(ch)], only={0}, feedback="Arjuna appears 3 times"))
    assert seen[0] == frame_text.MODEL and seen[-1] == frame_text.REPAIR_MODEL != frame_text.MODEL


def test_local_narrator_maps_edge_voices_to_kokoro_same_gender():
    """Edge unreachable at render start → the whole video is narrated by Kokoro, same gender (2026-11-07)."""
    import pipeline
    ctx = {"channel": {}, "opts": {"voice_spec": "edge:hi-IN-SwaraNeural", "lang": "hi"}, "narrator": "local"}
    assert pipeline._voice_kwargs(ctx, {})["voice"] == "kokoro:hf_alpha"
    assert pipeline._voice_kwargs(ctx, {"voice": "edge:hi-IN-MadhurNeural@pitch=-12Hz"})["voice"] == "kokoro:hm_omega"
    ctx["narrator"] = "edge"
    assert pipeline._voice_kwargs(ctx, {})["voice"] == "edge:hi-IN-SwaraNeural"


def test_kokoro_threads_are_bounded():
    """64 default torch threads thrashed under server load (70 s per sentence, renders failed at 180 s)."""
    from services import router
    assert 1 <= router.KOKORO_THREADS <= 16


def test_prepared_script_is_recognised_and_invalidated_by_narration_change():
    """prepare_script() runs the CPU part ahead of the render; the render skips it only for that exact script."""
    import pipeline
    s = {"_id": "t", "script": {"chunks": [{"voiceover": "a", "visual": "v", "cast": ["x"]}], "editor": {"factual_ok": True}}}
    assert not pipeline._prepared(s)
    s["script"]["editor"]["prepared_hash"] = pipeline._script_hash(s)
    assert pipeline._prepared(s)
    s["script"]["chunks"][0]["voiceover"] = "b"
    assert not pipeline._prepared(s)


def test_gemini_rotates_past_spent_and_suspended_keys(monkeypatch):
    """Several free keys: a key whose every model says daily quota → next key; a suspended key (403) → skipped."""
    import httpx
    from services import director, gemini
    monkeypatch.setattr(gemini, "gemini_keys", lambda: ["k1", "k2", "k3"])
    gemini._SPENT.clear()
    calls = []

    class R:
        def __init__(self, code, text):
            self.status_code, self.text = code, text

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}

    class C:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None):
            key = url.split("key=")[1]
            calls.append(key)
            if key == "k1":
                return R(429, '{"error": "Quota exceeded … GenerateRequestsPerDayPerProjectPerModel-FreeTier"}')
            if key == "k2":
                return R(403, '{"error": "Consumer has been suspended"}')
            return R(200, "")
    monkeypatch.setattr(httpx, "AsyncClient", C)
    out = asyncio.run(director._gemini("s", "p"))
    assert out == {"ok": True}
    assert gemini._SPENT.get("k1") == gemini._quota_day() and gemini._SPENT.get("k2") == "forever"
    assert gemini.gemini_key() == "k3"
    gemini._SPENT.clear()


def test_empty_narration_is_not_reused(tmp_path):
    """A 0-byte mp3 left by a stalled voice engine failed Chand Sadagar in ffmpeg: it must be removed and re-voiced."""
    import pipeline
    bad = tmp_path / "03.mp3"
    bad.write_bytes(b"")
    assert pipeline._audio_ok(bad) is False and not bad.exists()
    assert pipeline._audio_ok(tmp_path / "missing.mp3") is False


def test_extra_closing_lessons_are_trimmed_logic():
    """The lesson count that rejected Vikram: 3 trailing lesson scenes → the rule keeps the last two."""
    import tasks
    sc = [{"beat": "story", "voiceover": " ".join(["शब्द"] * 24)} for _ in range(28)] + \
         [{"beat": "lesson", "voiceover": " ".join(["सीख"] * 24)} for _ in range(3)]
    q = tasks._script_quality_issues({"chunks": sc}, 300)
    assert q.get("too_many_lessons") == 3
    les = [i for i, c in enumerate(sc) if c["beat"] == "lesson"]
    trimmed = {"chunks": sc[:les[0]] + sc[-2:]}
    assert "too_many_lessons" not in tasks._script_quality_issues(trimmed, 300)


def test_multishot_never_cuts_mid_sentence_and_rejoins_old_cuts():
    """Clause cuts were voiced as broken sentences and blocked videos at the final gate (2026-11-11)."""
    from services import multishot
    one_sentence = 'राजा ने कहा, "मैं जाऊँगा, चाहे कुछ भी हो", और वह चल पड़ा क्योंकि उसका संकल्प अटल था।'
    assert multishot.split_voiceover(one_sentence, 2) == [one_sentence]
    chunks = [{"voiceover": "पहला दृश्य पूरा वाक्य है।"},
              {"voiceover": "उसने तलवार उठाई,", "group": 1, "shot_index": 0, "shots_in_group": 2},
              {"voiceover": "और शत्रु की ओर दौड़ पड़ा।", "group": 1, "shot_index": 1, "shots_in_group": 2},
              {"voiceover": "अंत में सब शांत हो गया।"}]
    assert multishot.rejoin_fragments(chunks) == 1
    assert [c["voiceover"] for c in chunks][1] == "उसने तलवार उठाई, और शत्रु की ओर दौड़ पड़ा।"
    assert "group" not in chunks[1]  # a scene left with one shot is an ordinary scene again


def test_stopped_launch_never_starts_and_story_leftovers_are_stopped(monkeypatch):
    """A single-scene redraw given up while queued must never start its worker (2026-11-11 orphans)."""
    from services import studio_local
    started = []

    async def fake_exec(*a, **k):
        started.append(a)
        raise AssertionError("must not start")

    async def scenario():
        monkeypatch.setattr(studio_local.asyncio, "create_subprocess_exec", fake_exec)
        await studio_local._GLOBAL.acquire()  # the GPU is busy: the launch waits
        try:
            from pathlib import Path
            la = studio_local._launch(("story1", "sig", "S006", "r002"), ["py", "/x/batch.py"], Path("/tmp"), Path("/tmp/l.log"))
            assert studio_local.stop_story_launches("story1") == 1
        finally:
            studio_local._GLOBAL.release()
        try:
            await asyncio.wait_for(la.task, 2)
        except (asyncio.CancelledError, Exception):
            pass
        return la
    la = asyncio.run(scenario())
    assert la.cancelled and not started


def test_fact_check_failing_twice_rejects_before_drawing():
    """Neelkanth/Adhika rendered ~11 h and were blocked at the final gate for facts flagged before drawing."""
    import pipeline
    import pytest
    with pytest.raises(pipeline.StoryRejected):
        pipeline._fact_gate({}, {"factual_ok": False, "editor_notes": ["wrong king"]})
    pipeline._fact_gate({}, {"factual_ok": True})
    pipeline._fact_gate({}, {"factual_ok": False, "unavailable": True})  # no verdict: never blocks


def test_auto_repair_sends_no_free_text_feedback():
    """2026-11-12: a free-text note made the studio call its CPU director model, which timed out on every failing
    scene; automatic repairs must use the deterministic fresh composition (empty notes)."""
    import inspect
    import pipeline
    src = inspect.getsource(pipeline.auto_repair)
    assert 'notes="automatic repair' not in src
    assert 'notes=""' in src


def test_asura_suffix_is_the_same_character():
    from services import script_consistency
    story = {"characters": [{"id": "bana", "name": "Bana", "description": "x"}]}
    chunks = [{"visual": "Banasura stands on the rampart"}] * 3
    assert "Banasura" not in script_consistency._unknown_names(story, chunks)
    story2 = {"characters": [{"id": "b", "name": "Banasura", "description": "x"}]}
    assert "Bana" not in script_consistency._unknown_names(story2, [{"visual": "Bana stands tall"}] * 3)


def test_rescript_replans_the_cast():
    import inspect
    from services import autopilot
    src = inspect.getsource(autopilot)
    i = src.index('"autopilot_rescripts": done + 1')
    assert '"characters": []' in src[i:i + 300] and '"library_refs"' in src[i:i + 400]
    assert '"age_states": ""' in src[i:i + 600]      # 2026-11-22: the old script's age plan held three stories


def test_news_and_comment_triage_do_not_spend_gemini():
    """2026-11-12: the free Gemini keys are for the scripts; news/comment triage runs on the local model."""
    import inspect
    from services import engagement, news
    assert "gemini.chat_json" not in inspect.getsource(news.triage_item)
    assert "gemini.chat_json" not in inspect.getsource(engagement.triage_comments)


def test_news_pause_switch():
    import inspect
    import server
    import tasks
    assert "_news_ready" in inspect.getsource(server._delayed_workers)
    assert "news_paused" in inspect.getsource(tasks.run_news_job)


def test_still_texts_prepared_ahead_keep_the_approval(monkeypatch, tmp_path):
    """2026-11-12: frame_text runs in prepare (beside another render), and a prepared script stays prepared."""
    import asyncio
    import pipeline
    from services import frame_text

    monkeypatch.setattr(pipeline, "MEDIA_ROOT", tmp_path)
    chunks = [{"voiceover": "Arjuna lifts the bow.", "visual": "Arjuna lifts the bow", "cast": ["arjuna"]},
              {"voiceover": "Krishna smiles.", "visual": "Krishna smiles at him", "cast": ["krishna"]}]
    story = {"_id": "t1", "characters": [{"id": "arjuna", "name": "Arjuna"}, {"id": "krishna", "name": "Krishna"}],
             "script": {"chunks": chunks, "editor": {"factual_ok": True}}}
    h = pipeline._script_hash(story)
    story["script"]["editor"].update(approved_hash=h, prepared_hash=h)
    assert pipeline._prepared(story) and pipeline.frames_pending(story)

    async def fake_apply(st, chs, **kw):
        for c in chs:
            c.update(image_prompt=c["visual"], frame_text=frame_text.VERSION)
        return list(range(len(chs)))
    monkeypatch.setattr(frame_text, "apply", fake_apply)
    saved = {}

    async def set_story(**kw):
        saved.update(kw)

    async def setp(*a):
        pass
    assert asyncio.run(pipeline._prepare_frames("t1", story, set_story, setp)) is True
    assert pipeline._prepared(story) and not pipeline.frames_pending(story) and saved.get("script")
    assert asyncio.run(pipeline._prepare_frames("t1", story, set_story, setp)) is False  # nothing left to do
    chunks[1].pop("frame_text")  # the writer could not do this scene: tried once, then not pending again
    chunks[1]["frame_text_tried"] = frame_text.VERSION
    assert not pipeline.frames_pending(story)
    chunks[1]["frame_text"] = frame_text.VERSION
    (tmp_path / "frames" / "t1").mkdir(parents=True)
    (tmp_path / "frames" / "t1" / "00.png").write_bytes(b"x")
    chunks[0]["frame_text"] = "old"
    assert not pipeline.frames_pending(story)  # once drawing started, the render owns the texts


def test_animal_characters_have_their_own_head():
    from services.vision_qc import character_head as h
    assert h({"name": "Airavata", "id": "airavata", "description": "male, 50 (elephant years), four tusks"}) == "elephant"
    assert h({"name": "Garuda", "description": "golden wings"}) == "bird"
    assert h({"name": "The Lion", "id": "lion_1", "description": "a tawny lion"}) == "lion"
    assert h({"name": "Lord Ganesha", "description": "elephant head, pot belly"}) == "elephant"
    # roles, riders and ornaments are not heads
    assert h({"name": "Old Man Dev", "id": "horse_trader_1", "description": "Male, 60"}) == "human"
    assert h({"name": "Hemu (Horse)", "id": "hemu_horse", "description": "a lion-head crest on his helmet"}) == "human"
    assert h({"name": "Sage", "description": "sits by a tree trunk"}) == "human"


def test_unfinished_narration_is_completed_and_revoiced(monkeypatch):
    import asyncio
    import pipeline
    from services import director
    story = {"_id": "s", "script": {"chunks": [
        {"voiceover": "राजा ने वन में प्रवेश किया।"},
        {"voiceover": "इंद्र के वरदान के अनुसार,", "visual": "Indra blesses the king"},
        {"voiceover": "राजा ने सिर झुकाया।"}]}}
    sets = []

    class FakeColl:
        async def update_one(self, q, u):
            sets.append(u["$set"])

    class FakeDb:
        stories = FakeColl()

    async def load(_):
        return story
    monkeypatch.setattr(pipeline, "db", FakeDb())
    monkeypatch.setattr(pipeline, "_load_story", load)
    answers = iter([{"voiceover": "इंद्र के वरदान के अनुसार राजा को अपार बल मिला और वह आगे बढ़ा।"}])

    async def ask(*a, **k):
        return next(answers)
    monkeypatch.setattr(director, "ask", ask)
    assert asyncio.run(pipeline._complete_fragments("s", [1])) == [1]
    assert sets and sets[0]["script.chunks.1.voiceover"].endswith("।")
    assert sets[0]["script.chunks.1.voiceover_before_fix"] == "इंद्र के वरदान के अनुसार,"

    # an answer that is still unfinished, or repeats another line, is not kept
    answers2 = iter([{"voiceover": "राजा ने सिर झुकाया,"}, {"voiceover": "राजा ने वन में प्रवेश किया।"}])

    async def ask2(*a, **k):
        return next(answers2)
    monkeypatch.setattr(director, "ask", ask2)
    story["script"]["chunks"][1]["voiceover"] = "इंद्र के वरदान के अनुसार,"
    assert asyncio.run(pipeline._complete_fragments("s", [1, 1])) == []


def test_gate_queues_text_and_motion_repairs():
    import inspect
    import pipeline
    src = inspect.getsource(pipeline.quality_gate)
    assert '"text", "motion"' in src
    a = inspect.getsource(pipeline.auto_repair)
    assert "_complete_fragments" in a and '"motion"' in a


def test_stray_end_comma_is_corrected_without_revoicing(monkeypatch):
    import asyncio
    import pipeline
    story = {"_id": "s", "script": {"chunks": [
        {"voiceover": "शत्रुजित और मंत्री के बीच एक भीषण द्वंद्व हुआ, उनकी तलवारें बिजली की तरह टकरा रही थीं,"},
        {"voiceover": "जब राजा ने वन में बहुत दूर तक चलकर एक पुराना मंदिर देखा,"}]}}
    sets = []

    class FakeColl:
        async def update_one(self, q, u):
            sets.append(u["$set"])

    class FakeDb:
        stories = FakeColl()

    async def load(_):
        return story

    async def ask(*a, **k):
        raise RuntimeError("no model in this test")
    from services import director
    monkeypatch.setattr(pipeline, "db", FakeDb())
    monkeypatch.setattr(pipeline, "_load_story", load)
    monkeypatch.setattr(director, "ask", ask)
    assert asyncio.run(pipeline._complete_fragments("s", [0, 1])) == []   # nothing needs new audio
    assert story["script"]["chunks"][0]["voiceover"].endswith("थीं।")
    assert story["script"]["chunks"][1]["voiceover"].endswith(",")       # a "जब …," clause is not closed by a full stop


def test_failed_renders_get_spaced_retries():
    import inspect
    from services import autopilot
    src = inspect.getsource(autopilot)
    assert 'MAX_RENDER_RETRIES' in src and '"render_retries": done + 1' in src and "age > 1800" in src
    assert '"Voice generation failed"' in src


def test_repair_that_changes_no_picture_is_reported(monkeypatch, tmp_path):
    import asyncio
    import health
    import pipeline
    monkeypatch.setattr(pipeline, "MEDIA_ROOT", tmp_path)
    (tmp_path / "frames" / "s").mkdir(parents=True)
    (tmp_path / "frames" / "s" / "00.png").write_bytes(b"old")
    (tmp_path / "frames" / "s" / "01.png").write_bytes(b"old")
    story = {"_id": "s", "title_english": "T", "media": {"auto_repairs": 1}, "script": {"chunks": [{}, {}]}}
    sets, sent = [], []

    class FakeColl:
        async def update_one(self, q, u):
            sets.append(u["$set"])

    class FakeDb:
        stories = FakeColl()

    async def load(_):
        return story

    async def regen(sid, i, setp, kind, notes, gate, **kw):
        if i == 1:
            (tmp_path / "frames" / "s" / "01.png").write_bytes(b"new")

    async def gate(*a, **k):
        return {}

    async def setp(*a):
        pass
    monkeypatch.setattr(pipeline, "db", FakeDb())
    monkeypatch.setattr(pipeline, "_load_story", load)
    monkeypatch.setattr(pipeline, "regenerate_segment", regen)
    monkeypatch.setattr(pipeline, "quality_gate", gate)
    monkeypatch.setattr(health, "telegram", lambda t: sent.append(t))
    from unittest.mock import AsyncMock
    monkeypatch.setattr(pipeline, "_load_channel", AsyncMock(return_value={}))
    monkeypatch.setattr(pipeline, "_restitch", AsyncMock(return_value=tmp_path / "final.mp4"))
    monkeypatch.setattr(pipeline, "set_story_async", AsyncMock())
    monkeypatch.setattr(pipeline.media, "ffprobe_duration", lambda _: 10)
    asyncio.run(pipeline.auto_repair("s", setp, {"visual": [0, 1]}))
    assert {"media.repair_unchanged": {"1": "the redraw returned the same picture"}} in sets
    assert sent and "scenes [1]" in sent[0]


def test_rework_sweeper_and_owner_notice_are_wired():
    import inspect
    import pipeline
    from services import autopilot
    sw = inspect.getsource(autopilot._sweep_rework)
    assert 'enqueue("recover"' in sw and '"media.auto_repairs": 0' in sw and "REWORK_SKIP" in sw
    assert "_sweep_rework()" in inspect.getsource(autopilot.tick)
    g = inspect.getsource(pipeline.quality_gate)
    assert "owner_told" in g and "sweep_left" in g


def test_owner_edited_scene_is_never_redrawn_by_a_repair(monkeypatch, tmp_path):
    import asyncio
    import pipeline
    monkeypatch.setattr(pipeline, "MEDIA_ROOT", tmp_path)
    story = {"_id": "s", "media": {"auto_repairs": 1, "image_edits": {"0": [{"op": "edit"}]}}, "script": {"chunks": [{}, {}]}}
    done = []

    class FakeColl:
        async def update_one(self, q, u):
            pass

    class FakeDb:
        stories = FakeColl()

    async def load(_):
        return story

    async def regen(sid, i, setp, kind, notes, gate, **kw):
        done.append((i, kind))

    async def gate(*a, **k):
        return {}

    async def setp(*a):
        pass
    monkeypatch.setattr(pipeline, "db", FakeDb())
    monkeypatch.setattr(pipeline, "_load_story", load)
    monkeypatch.setattr(pipeline, "regenerate_segment", regen)
    monkeypatch.setattr(pipeline, "quality_gate", gate)
    from unittest.mock import AsyncMock
    monkeypatch.setattr(pipeline, "_load_channel", AsyncMock(return_value={}))
    monkeypatch.setattr(pipeline, "_restitch", AsyncMock(return_value=tmp_path / "final.mp4"))
    monkeypatch.setattr(pipeline, "set_story_async", AsyncMock())
    monkeypatch.setattr(pipeline.media, "ffprobe_duration", lambda _: 10)
    asyncio.run(pipeline.auto_repair("s", setp, {"visual": [0, 1]}))
    assert done == [(1, "visual")]


def test_auto_repair_redraws_fresh_without_the_failed_picture():
    import inspect
    import pipeline
    a = inspect.getsource(pipeline.auto_repair)
    assert 'fresh=kind in ("visual", "all")' in a
    r = inspect.getsource(pipeline.regenerate_segment)
    assert "studio_repair.scene(aid, index, refs, _repair_prompts" in r


def test_frame_gate_ends_on_its_best_attempt(monkeypatch, tmp_path):
    import asyncio
    import pipeline
    from services import studio_repair, vision_qc
    monkeypatch.setattr(pipeline, "MEDIA_ROOT", tmp_path)
    frame = tmp_path / "00.png"
    frame.write_bytes(b"first")
    results = iter([{"ok": False, "issues": ["x"]}, {"ok": False, "issues": ["x", "y", "z"]}])
    monkeypatch.setattr(vision_qc, "enabled", lambda: True)

    async def check(story, chunk, f):
        return next(results)
    monkeypatch.setattr(vision_qc, "frame_check", check)
    monkeypatch.setattr(studio_repair, "available", lambda: False)

    async def regen(ctx, i, chunk, f, fb, n):
        f.write_bytes(b"worse")
    monkeypatch.setattr(pipeline, "_regenerate_frame", regen)
    monkeypatch.setattr(pipeline, "FRAME_QC_RETRIES", 1)
    ctx = {"mode": "slide", "story": {"_id": "s", "characters": []}, "story_id": "s", "frame_qc": {}, "chunks": [{}] * 10}
    out = asyncio.run(pipeline.frame_gate(ctx, 0, {"cast": []}, frame))
    assert frame.read_bytes() == b"first" and out["issues"] == ["x"]
    assert any("kept the best attempt" in a for a in out["actions"])


def test_redraw_prompt_names_the_fix_positively():
    import pipeline
    cast = [{"name": "Goddess Lakshmi"}, {"name": "Lord Indra"}]
    line = pipeline._fix_lines({"image_prompt": "Wide shot"}, cast, ["1 figure(s) with a elephant head but this scene's cast has 0"])
    assert "exactly 2 figures" in line and "Lakshmi" in line and "elephant" not in line.lower()
    assert pipeline._fix_lines({}, cast, []) == ""
    assert "close-up" in pipeline._fix_lines({"image_prompt": "Close-up of the sage"}, cast[:1], ["Sage appears 7 times"])


def test_descriptions_are_cut_at_a_clause_not_mid_word():
    import pipeline
    v = ("Vishnu: human face, blue skin, tall golden crown, yellow silk dhoti, exactly four arms: upper right hand a spinning "
         "discus, upper left hand a white conch, lower right hand a golden mace, lower left hand a pink lotus; Kaustubha")
    out = pipeline._clause_cut(v, 150)
    assert len(out) <= 150 and v.startswith(out) and not out.endswith((",", " ")) and out.split()[-1] in v.split(", ")[-3] + " conch mace discus dhoti"
    assert pipeline._clause_cut("short text", 150) == "short text"


def test_close_up_does_not_invite_bystanders():
    from services import scene_direction as sd
    assert not sd.allows_extras({"image_prompt": "Close-up of Sage Dadhichi's face, illusions of a grand palace",
                                 "visual": "the palace of illusions"})
    assert sd.allows_extras({"image_prompt": "Wide shot of the palace hall", "visual": "the palace hall"})
    assert sd.allows_extras({"image_prompt": "Close-up of the king", "crowd": True})


def test_low_virality_gets_automatic_improvement_rounds():
    import inspect
    import pipeline
    from services import autopilot
    g = inspect.getsource(pipeline.quality_gate)
    assert '"media.improve_wanted"' in g and "imported_verbatim" in g and "owner_locked" in g
    assert 'enqueue("improve"' not in g  # never from inside the gate (it also runs inside an improve job)
    q = inspect.getsource(autopilot._queue_improvement)
    assert 'enqueue("improve"' in q and ">= 2" in q
    assert "_queue_improvement()" in inspect.getsource(autopilot.tick)


def test_two_render_slots_never_the_same_story():
    import inspect
    import job_queue
    src = inspect.getsource(job_queue._claim_next)
    assert job_queue.RENDER_SLOTS >= 2 and "busy_stories" in src and '"$nor"' in src


def test_a_fixed_line_is_never_rewritten_again(monkeypatch):
    import asyncio
    import pipeline
    from services import director
    story = {"_id": "s", "script": {"chunks": [{"voiceover": "राजा ने वन में प्रवेश किया और ऋषि को प्रणाम किया।"}]}}

    class FakeColl:
        async def update_one(self, q, u):
            raise AssertionError("must not write")

    class FakeDb:
        stories = FakeColl()

    async def load(_):
        return story

    async def ask(*a, **k):
        raise AssertionError("must not ask the model")
    monkeypatch.setattr(pipeline, "db", FakeDb())
    monkeypatch.setattr(pipeline, "_load_story", load)
    monkeypatch.setattr(director, "ask", ask)
    assert asyncio.run(pipeline._complete_fragments("s", [0])) == []


def test_repairs_come_before_new_renders():
    import job_queue
    assert job_queue.PRIORITY["auto_repair"] < job_queue.PRIORITY["produce"]
    assert job_queue.PRIORITY["improve"] < job_queue.PRIORITY["produce"]


def test_duplicate_cast_ids_are_dropped_not_held():
    from services import scene_direction as sd
    story = {"characters": [{"id": "virasena", "name": "King Virasena"}]}
    ch = [{"visual": "the king looks at the loom", "cast": ["virasena", "virasena"]}]
    sd.reconcile_cast(story, ch)
    assert ch[0]["cast"] in (["virasena", "virasena"], ["virasena"])  # untouched when the text names nobody
    ch2 = [{"visual": "King Virasena looks at the loom", "cast": ["virasena", "virasena"]}]
    sd.reconcile_cast(story, ch2)
    assert ch2[0]["cast"] == ["virasena"]
    import inspect
    import pipeline
    assert "list(dict.fromkeys(_ch[\"cast\"]))" in inspect.getsource(pipeline.produce_video)


def test_style_polish_is_not_a_fact_error():
    """Usha & Aniruddha 2026-11-12: factual_ok false with only editorial notes rejected a faithful script."""
    import inspect
    import pipeline
    import pytest
    src = inspect.getsource(pipeline._editor_pass)
    assert "not fact_errors" in src and 'editor["factual_ok"] = True' in src
    with pytest.raises(pipeline.StoryRejected) as e:
        pipeline._fact_gate({}, {"factual_ok": False, "fact_errors": [{"index": 3, "wrong": "Arjuna fights Bana",
                                                                        "source_says": "Balarama and Pradyumna"}]})
    assert "scene 4: Arjuna fights Bana" in str(e.value)


def test_retention_drops_map_to_scenes():
    from services import channel_learning as cl
    curve = [[0.0, 1.0], [0.02, 0.9], [0.25, 0.85], [0.5, 0.4], [0.75, 0.35], [1.0, 0.3]]
    starts = [(0, 0.0), (1, 10.0), (2, 20.0), (3, 30.0)]
    chunks = [{"voiceover": "a"}, {"voiceover": "b"}, {"voiceover": "c"}, {"voiceover": "d"}]
    d = cl.drops(curve, 40.0, starts, chunks, top=1)
    assert d[0]["scene"] == 3 and d[0]["at_s"] == 20.0 and d[0]["narration"] == "c"


def test_retention_drops_never_blame_a_scene_without_timing():
    """2026-11-26: ffprobe was not on the stats service's PATH, every scene started at 0 s and each drop at 9-20 s was
    reported on the closing line — the playbook then learned a rule from it."""
    from services import channel_learning as cl
    curve = [[0.0, 1.0], [0.02, 0.9], [0.25, 0.85], [0.5, 0.4], [0.75, 0.35], [1.0, 0.1]]
    chunks = [{"voiceover": "a"}, {"voiceover": "b"}]
    unknown = cl.drops(curve, 40.0, [], chunks, top=1)
    assert unknown[0]["scene"] is None and unknown[0]["narration"] == ""
    ending = cl.drops(curve, 40.0, [(0, 0.0), (1, 10.0)], chunks, top=2, end=30.0)
    assert [d["scene"] for d in ending] == [2, None]  # biggest fall at 20 s, then one at 40 s
    assert [d.get("part") for d in ending if d["scene"] is None] == ["ending"]


def test_retention_scene_starts_follow_the_dissolve_and_fail_closed(monkeypatch):
    from services import channel_learning as cl
    story = {"_id": "x", "script": {"chunks": [{"voiceover": "a"}, {"voiceover": "b"}, {"voiceover": "c"}]},
             "media": {"outro_sec": 5.0}}
    monkeypatch.setattr(cl, "_probe_s", lambda p: 10.0)
    starts, end = cl._scene_starts(story, 0.25, 34.5)
    assert starts == [(0, 0.0), (1, 9.75), (2, 19.5)] and end == 29.5
    assert cl._scene_starts(story, 0.25, 90.0) == ([], 0.0)  # the upload is a different cut

    def broken(p):
        raise FileNotFoundError("ffprobe")
    monkeypatch.setattr(cl, "_probe_s", broken)
    assert cl._scene_starts(story, 0.25, 34.5) == ([], 0.0)


def test_playbook_reaches_topic_script_and_title_prompts():
    import inspect
    from services import agents, autopilot, script_staged
    assert "channel_learning.prompt_block" in inspect.getsource(agents.write_script)
    assert "channel_learning.prompt_block" in inspect.getsource(agents.make_metadata)
    assert "channel_learning.prompt_block" in inspect.getsource(script_staged.write)
    assert "channel_learning.prompt_block" in inspect.getsource(autopilot._plan_topics)
    assert "channel_learning.spawn()" in inspect.getsource(autopilot.tick)


def test_gemini_counts_requests_and_never_resends_a_timeout(monkeypatch):
    import asyncio
    import httpx
    import pytest
    from services import director, gemini
    counted, posts = [], []

    async def used():
        return {}

    async def count(kid, model, spent=False):
        counted.append((model, spent))

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None):
            posts.append(url)
            raise httpx.ReadTimeout("slow")
    monkeypatch.setattr(director, "_requests_used", used)
    monkeypatch.setattr(director, "_count_request", count)
    monkeypatch.setattr(director.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(gemini, "gemini_key", lambda: "k1")
    with pytest.raises(RuntimeError) as e:
        asyncio.run(director._gemini("s", "p"))
    assert "not retried" in str(e.value) and len(posts) == 1 and counted == [(gemini.TEXT_MODELS[0], False)]


def test_a_used_up_model_is_skipped(monkeypatch):
    import asyncio
    from services import director, gemini
    monkeypatch.setattr(gemini, "TEXT_MODELS", [gemini.TEXT_MODELS[0], "second-model"])
    kid = director._key_id("k1")
    m0 = gemini.TEXT_MODELS[0].replace(".", "_")

    async def used():
        return {f"{kid}:{m0}": director.PER_MODEL_DAY}
    posts = []

    class R:
        status_code = 200

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "{\"ok\": 1}"}]}}]}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None):
            posts.append(url)
            return R()

    async def count(*a, **k):
        pass
    monkeypatch.setattr(director, "_requests_used", used)
    monkeypatch.setattr(director, "_count_request", count)
    monkeypatch.setattr(director.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(gemini, "gemini_key", lambda: "k1")
    assert asyncio.run(director._gemini("s", "p")) == {"ok": 1}
    assert gemini.TEXT_MODELS[0] not in posts[0] and gemini.TEXT_MODELS[1] in posts[0]


def test_gemini_empty_answer_tries_the_next_model(monkeypatch):
    import asyncio
    from services import director, gemini
    monkeypatch.setattr(gemini, "TEXT_MODELS", [gemini.TEXT_MODELS[0], "second-model"])
    answers = [{"candidates": [{"finishReason": "SAFETY"}]},
               {"candidates": [{"content": {"parts": [{"text": "{\"ok\": 2}"}]}}]}]
    posts = []

    class R:
        status_code = 200

        def __init__(self, d):
            self.d = d

        def json(self):
            return self.d

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None):
            posts.append(url)
            return R(answers[len(posts) - 1])

    async def used():
        return {}

    async def count(*a, **k):
        pass
    monkeypatch.setattr(director, "_requests_used", used)
    monkeypatch.setattr(director, "_count_request", count)
    monkeypatch.setattr(director.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(gemini, "gemini_key", lambda: "k1")
    assert asyncio.run(director._gemini("s", "p")) == {"ok": 2} and len(posts) == 2


def test_a_repair_planned_inside_a_running_job_is_not_lost():
    import inspect
    import pipeline
    from services import autopilot
    assert '"media.repair_wanted": todo' in inspect.getsource(pipeline.quality_gate)
    assert "_queue_wanted_repair()" in inspect.getsource(autopilot.tick)


def test_changed_scene_is_redrawn_alone_and_a_revert_remakes_it(tmp_path, monkeypatch):
    import inspect
    import pipeline
    monkeypatch.setattr(pipeline, "MEDIA_ROOT", tmp_path)
    (tmp_path / "frames" / "s").mkdir(parents=True)
    (tmp_path / "frames" / "s" / "03.png").write_bytes(b"x")
    pipeline._invalidate_caches("s", {3})
    assert not (tmp_path / "frames" / "s" / "03.png").exists() and (tmp_path / "frames" / "s" / "03.redraw").exists()
    assert "studio_repair.scene" in inspect.getsource(pipeline._ai_frame)
    src = inspect.getsource(pipeline.improve_video)
    assert src.index("_invalidate_caches(story_id, changed)", src.index("if not accepted")) > src.index("if not accepted")


def test_clip_without_narration_is_re_voiced():
    import inspect
    from services import video_qc
    src = inspect.getsource(video_qc.analyse)
    assert '"narration_in_clips"' in src and "spans[0][0] < 0.3" in src and "| {i + 1 for i in mute}" in src
