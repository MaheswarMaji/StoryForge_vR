"""2026-11-22 (owner): Mandhata was crowned, ruled and went to war as a swaddled baby. The script said "A grown-up
Mandhata"; the planner had no cue for growing up."""
from services import life_stages

BABY = {"id": "mandhata", "name": "Mandhata",
        "description": "Male newborn infant, fair radiant skin tone, fine soft dark hair, bright curious dark eyes."}


def _plan(*visuals, c=BABY):
    chunks = [{"visual": v, "cast": [c["id"]]} for v in visuals]
    return life_stages.plan({"characters": [c]}, chunks).get(c["id"], {})


def test_grown_up_mandhata_is_adult_from_that_scene_on():
    assert _plan("The baby Mandhata looking up at Indra, who is smiling down at him.",
                 "A grown-up Mandhata standing on a battlefield, holding a bow, with a vast army behind him.",
                 "King Yuvanashva, older now, watching Mandhata being crowned as King.",
                 "Mandhata sitting on the throne, listening to a group of happy villagers.") \
        == {1: "adult", 2: "adult", 3: "adult"}


def test_an_infant_doing_an_adults_deed_has_grown_up():
    for deed in ("Mandhata kneels as the priest places a jeweled crown upon his head.",
                 "Mandhata leads his army onto the battlefield.",
                 "Mandhata seated upon a gilded throne, listens intently."):
        assert _plan(deed) == {0: "adult"}, deed


def test_a_real_infant_stays_an_infant():
    assert _plan("Lord Indra holding the baby Mandhata.",
                 "The infant Mandhata lies in a cradle beside the throne.",
                 "Baby Mandhata on the king's lap as he sits on the throne.") == {}


def test_a_child_hero_is_not_aged_by_a_deed():
    boy = {"id": "abhi", "name": "Dhruva", "description": "Male, 5 years old boy, bright eyes"}
    assert _plan("Dhruva stands on the battlefield holding a bow.", c=boy) == {}
    assert _plan("An adult Dhruva rules.", c=boy) == {0: "adult"}


def test_an_adults_base_is_untouched():
    king = {"id": "y", "name": "Yayati", "description": "Male, 35 years old king, black beard"}
    assert _plan("A grown-up Yayati seated on the throne.", c=king) == {}


DHRUVA = {"id": "dhruva", "name": "Dhruva",
          "description": "A 5-year-old boy with light brown skin, large innocent eyes, and long black hair"}


def test_young_names_a_child_hero_himself_not_a_teenager():
    from services import cast_design
    assert cast_design.age(DHRUVA) == 5
    assert _plan("Young Dhruva eagerly looking toward his father on the royal throne.",
                 "Lord Vishnu bending down with compassionate smile toward little Dhruva.",
                 "A grand montage showing King Dhruva ruling justly.", c=DHRUVA) == {2: "adult"}


def test_teenage_still_means_youth():
    assert _plan("Teenage Dhruva practises archery.", c=DHRUVA) == {0: "youth"}
