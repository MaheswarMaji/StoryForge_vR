"""Life-stage planner fixtures (2026-10-26): Yayati's curse, Kapila's 'Baby Kapila' trap, time jumps, attire periods."""
from services import life_stages


def _story(chars, visuals, casts):
    return {"characters": chars, "script": {"chunks": [{"visual": v, "cast": c} for v, c in zip(visuals, casts)]}}


def _plan(st):
    p = life_stages.plan(st, st["script"]["chunks"])
    return {k: {i + 1: s for i, s in v.items()} for k, v in p.items()}


YAYATI = {"id": "yayati", "name": "King Yayati", "description": "Male, 35 years old, fair skin, crimson red silk, gold crown"}
PURU = {"id": "puru", "name": "Puru", "description": "Male, 18 years old, tan skin, forest green attire"}


def test_curse_old_until_young_again_and_renunciation_period():
    st = _story([YAYATI, PURU], [
        "A split screen showing a young Yayati and Puru",            # 1 young = his own portrait
        "Old Yayati prostrating before the sage",                     # 2 old
        "Puru kneeling before his father",                            # 3 still old (no cue)
        "Yayati standing tall and young again",                       # 4 base
        "Puru now appearing as a frail old man, leaning on a staff",  # 5 Puru old
        "Elderly King Yayati, dressed in simple saffron robes, walks to the mountains",  # 6 old ascetic
    ], [["yayati", "puru"], ["yayati"], ["yayati", "puru"], ["yayati"], ["puru"], ["yayati"]])
    p = _plan(st)
    assert p["yayati"] == {2: "old", 3: "old", 6: "old_ascetic"}
    assert p["puru"] == {5: "old"}


def test_baby_namesake_and_relationship_words_are_not_ages():
    kap = {"id": "kapila", "name": "Lord Kapila", "description": "youthful beardless divine sage about 22"}
    baby = {"id": "baby_kapila", "name": "Baby Kapila", "description": "newborn baby"}
    dev = {"id": "devahuti", "name": "Devahuti", "description": "young woman, fair skin"}
    st = _story([kap, baby, dev], ["Devahuti holding Baby Kapila at the forest hermitage", "her child Kapila teaches",
                                   "Lord Kapila sits beneath the tree"],
                [["devahuti", "baby_kapila"], ["kapila", "devahuti"], ["kapila"]])
    assert _plan(st) == {}


def test_time_jump_ages_everyone():
    king = {"id": "dhruva", "name": "Dhruva", "description": "Male, 10 years old boy prince, yellow silk"}
    st = _story([king], ["Dhruva leaves for the forest", "Thirty years later Dhruva rules the kingdom",
                         "Dhruva on the throne"], [["dhruva"]] * 3)
    assert _plan(st) == {"dhruva": {2: "adult", 3: "adult"}}


def test_hindi_time_jump():
    assert life_stages._jump("और कई वर्ष बाद राजा लौटे") == 15
    assert life_stages._jump("Twelve years passed") == 12


def test_stage_costume_avoids_cast_and_own_colours():
    v = life_stages.variant(PURU, "old", [YAYATI], [])
    assert not (life_stages._colours_in(v["costume"]) & {"green", "red", "crimson", "gold"})
    assert v["id"] == "puru_old" and "72" in v["description"]


BEARDED = {"id": "yayati", "name": "King Yayati",
           "description": "Male, 35 years old, fair skin, a thick black upturned moustache and a short trimmed black beard, "
                          "dark brown eyes, long wavy black hair tied in a royal knot, thick black eyebrows, crimson silk"}


def test_old_stage_recolours_every_hair_including_beard_and_moustache():
    v = life_stages.variant(BEARDED, "old", [], [])
    d = v["description"].lower()
    assert "black" not in d.split("; now")[0], d
    assert "white upturned moustache" in d and "white beard" in d and "white hair" in d and "white eyebrows" in d
    assert life_stages.contradictions(v["description"], "old") == []
    assert "dark brown eyes" in d  # eyes are not hair


def test_young_stage_from_white_haired_base_and_contradiction_guard():
    sage = {"id": "sage", "name": "Sage", "description": "Male, 70 years old, long white hair and a white beard, ochre robes"}
    v = life_stages.variant(sage, "youth", [], [])
    assert life_stages.contradictions(v["description"], "youth") == []
    assert life_stages.contradictions("black hair and a black beard", "old") == ["black hair", "black beard"]


def test_legacy_old_variant_has_no_dark_beard():
    from services import cast_design
    d = cast_design.old_variant(BEARDED)["description"].lower()
    assert "black" not in d, d


def test_consistency_fixes_scene_hair_and_flags_self_contradiction():
    from services import script_consistency
    old = life_stages.variant(BEARDED, "old", [], [])
    bad = dict(old, id="yayati_old", description=old["description"] + "; a thick black beard")
    st = _story([BEARDED, bad], ["Old King Yayati strokes his black beard on the throne"], [["yayati_old"]])
    iss = script_consistency.check(st, st["script"]["chunks"], fix=True)
    kinds = {x["kind"] for x in iss}
    assert "description" in kinds and "stage_text" in kinds
    assert "white beard" in st["script"]["chunks"][0]["visual"]


def test_library_name_matching_is_spelling_and_title_insensitive_but_not_epithets():
    from services.character_library import canon, keys
    assert canon("Narada Muni") == canon("Devarshi Narada") == canon("Narad")
    assert canon("Sita") != canon("Sati") and canon("Devahuti") != canon("Devayani")
    assert canon("Baby Kapila") != canon("Lord Kapila") and canon("Old King Yayati") != canon("King Yayati")
    arjuna = {"name": "Arjuna", "aliases": ["Dhananjaya"]}
    assert not (keys({"name": "Dhananjay"}) & keys(arjuna))          # an epithet needs an exact match
    assert keys({"name": "Divine Being (Vishnu)"}) & keys({"name": "Vishnu"})
    assert keys({"name": "Indra (Disguised)"}) & keys({"name": "Indra"})


def test_consistency_blocks_one_name_for_three_characters_and_unknown_lead():
    from services import script_consistency
    chars = [{"id": f"hemu_{k}", "name": "Hemu", "description": "Male, 30 years old"} for k in ("warrior", "horse", "prince")]
    st = _story(chars, [f"Veer {v} the horses" for v in ("examining", "presenting", "riding", "watching")], [["hemu_prince"]] * 4)
    iss = script_consistency.check(st, st["script"]["chunks"], fix=False)
    assert {x["kind"] for x in iss if x.get("blocking")} == {"name_collision", "unknown_name"}


def test_adoption_ignores_hyphenated_compounds():
    import asyncio
    from services import script_consistency
    import re
    rx = r"(?<![-\w])(?:(?:Lord|Sage)\s+)?([A-Z][a-z]{2,})(?![-\w])"
    assert [m.group(1) for m in re.finditer(rx, "Vasishta raises the Brahma-danda before Lord Brahma")] == ["Vasishta", "Brahma"]


def test_still_text_rules_from_the_four_redraw_root_cause():
    from services import frame_text as F, scene_direction as sd
    # scene 33: unnamed people in the still text are detected (they must become crowd, never "Nobody else")
    assert F.extras_named("Wide shot of King Yayati on a couch, surrounded by food and beautiful women", ["King Yayati"]) == ["women"]
    assert F.extras_named("Medium shot of Sage Shukracharya speaking to Old King Yayati", ["Sage Shukracharya", "Old King Yayati"]) == []
    # multi-shot labels never reach the still writer
    assert F._source({"visual": "Yayati returning to the old Puru. — King Yayati in the moment of action"}) == "Yayati returning to the old Puru."
    assert F._source({"visual": "A voice booms. — the whole scene and its setting"}) == "A voice booms."
    # "reclines … melancholic" is awake
    assert sd.pose_of({"name": "King Yayati"}, "King Yayati reclines on a silk couch, frowning") == "reclining"
    assert sd.pose_of({"name": "King Yayati"}, "King Yayati lies asleep on a couch") == "lying asleep"
    # telling-not-showing clip prompts are recognised; real staging is not
    assert F.ABSTRACT.search("Show Yayati's acceptance of his mistakes") and not F.ABSTRACT.search("Shukracharya explains the condition")
