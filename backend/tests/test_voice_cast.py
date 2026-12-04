"""Voice casting (services/voice_cast, services/gemini_voice), subtitles (services/subtitles) and the history
research quote check (services/history_research) — owner 2026-11-21."""
from services import gemini_voice as gv
from services import history_research as hr
from services import subtitles as st
from services import voice_cast as vc


def test_split_parts_keeps_narration_around_a_quote():
    line = "पुत्र ने उत्तर दिया, 'पिताजी, मैं अभी जीवन का आनंद लेना चाहता हूँ।' और वह चला गया।"
    parts = vc.split_parts(line, [{"who": "puru", "text": "'पिताजी, मैं अभी जीवन का आनंद लेना चाहता हूँ।'"}])
    assert [p["who"] for p in parts] == ["N", "puru", "N"]
    assert parts[0]["text"] == "पुत्र ने उत्तर दिया"


def test_split_parts_ignores_a_quote_that_is_not_in_the_line():
    assert vc.split_parts("वह बोला।", [{"who": "x", "text": "कुछ और"}]) == [{"who": "N", "text": "वह बोला।"}]
    whole = vc.split_parts("रुको कृष्ण!", [{"who": "ky", "text": "रुको कृष्ण!"}])
    assert whole == [{"who": "ky", "text": "रुको कृष्ण!"}]


def test_parts_of_falls_back_to_narration_when_the_line_changed():
    cast = {"narrator": "gemini:Charon", "characters": {"ky": "gemini:Fenrir"},
            "parts": {"0": [{"who": "ky", "text": "पुराना वाक्य"}]}}
    got = vc.parts_of(cast, 0, {"voiceover": "नया वाक्य"})
    assert got == [{"who": "N", "text": "नया वाक्य", "voice": "gemini:Charon"}]


def test_gender_guess():
    assert vc.guess_gender({"name": "Satyabhama", "description": "a proud queen of Dwarka"}) == ("female", "adult")
    assert vc.guess_gender({"name": "Upamanyu", "description": "a young boy, son of a sage"})[1] == "child"
    assert vc.gender_of("gemini:Gacrux") == "male" and vc.gender_of("chatterbox:default") == "female"


def test_batches_hold_at_most_two_voices():
    lines = [{"key": str(i), "speaker": s, "voice": v, "text": "x" * 50} for i, (s, v) in enumerate(
        [("Narrator", "Charon"), ("KY", "Fenrir"), ("Narrator", "Charon"), ("KR", "Puck"), ("Narrator", "Charon")])]
    bs = gv.batches(lines)
    assert all(len(set(b["voices"].values())) <= 2 for b in bs)
    assert [ln["key"] for b in bs for ln in b["lines"]] == ["0", "1", "2", "3", "4"]   # order kept
    assert "KY: " in gv.prompt(bs[0], "Read")


def test_cut_points_use_the_long_pauses_near_the_expected_places():
    # three lines of equal length in 30 s; long pauses at 10 and 20 s, short breaths elsewhere
    sil = [(4.0, 4.3), (9.2, 10.8), (14.0, 14.3), (19.3, 20.9), (25.0, 25.3)]
    cuts = gv.cut_points(sil, [100, 100, 100], 30.0)
    assert cuts == [10.0, 20.1]
    assert gv.cut_points([(4.0, 4.3)], [100, 100, 100], 30.0) is None          # too few pauses: batch not used


def test_subtitle_pieces_merge_tiny_ones_and_respect_length():
    p = st.pieces("अरे! भाग कहाँ रहे हो? " + "बहुत लंबा वाक्य " * 12 + "।")
    assert p[0] == "अरे! भाग कहाँ रहे हो?"
    assert all(len(x) <= st.MAX_LINE * 2 for x in p)


def test_cues_follow_the_scene_speech_and_srt_format():
    cues = st.cues_for([{"start": 10.0, "end": 16.0, "text": "पहला वाक्य यहाँ है। दूसरा वाक्य भी यहाँ है।",
                         "speech": [(0.5, 5.5)]}])
    assert cues[0][0] == 10.5 and abs(cues[-1][1] - 15.5) < 0.01
    out = st.srt(cues)
    assert out.startswith("1\n00:00:10,500 --> ")


def test_quote_must_really_be_on_the_page():
    page = "The battle of Talikota was fought in January 1565, and the city was sacked for months afterwards."
    assert hr.quote_on_page("the battle of Talikota was fought in January 1565", page)
    assert not hr.quote_on_page("the battle of Talikota was fought in March 1565", page)
    assert not hr.quote_on_page("Talikota", page)                                   # too short to prove anything
