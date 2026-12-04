"""Ages of India: script checks (services/history_script), scene conversion, maps (services/history_maps) and cards
(services/history_cards)."""
import pytest

from services import history_cards as hc
from services import history_maps as hm
from services import history_script as hs

SHEET = {"facts": [{"id": "F1", "fact": "Vijayanagara fell after the battle of Talikota.", "when": "A.D. 1565",
                    "quote": "the battle was fought in 1565"},
                   {"id": "F2", "fact": "Krishnadevaraya ruled the empire.", "when": "1509-1529", "quote": "..."}]}
GAZ = {"Hampi": (76.46, 15.33), "Talikota": (76.31, 16.47)}


def _script(scenes):
    return {"scenes": scenes}


def _scene(vo, facts=("F1",), **kw):
    return {"section": "act3", "voiceover": vo, "facts": list(facts), "kind": "painting", "visual": "Wide shot", **kw}


def test_scene_must_cite_known_facts_and_say_only_their_years():
    probs = hs.code_check(_script([_scene("In 1565 the city fell.", years=[1565]),
                                   _scene("In 1566 it burned.", years=[1566]),
                                   _scene("Nobody knows why.", facts=())]), SHEET, GAZ)
    assert 0 not in probs
    assert any("1566" in p for p in probs[1])
    assert any("cites no fact" in p for p in probs[2])


def test_editorial_rules():
    probs = hs.code_check(_script([_scene("The Muslim army crushed the Hindu kingdom."),
                                   _scene("The field ran bloody."),
                                   {**_scene("A guru speaks."), "visual": "Close-up of Guru Nanak teaching"}]), SHEET, GAZ)
    assert any("communal" in p for p in probs[0])
    assert any("gore" in p for p in probs[1])
    assert any("prophet" in p.lower() or "guru" in p.lower() for p in probs[2])


def test_map_places_need_verified_coordinates_and_length_is_checked():
    sc = {**_scene("The armies met."), "kind": "map",
          "map": {"places": [{"name": "Hampi"}, {"name": "Atlantis"}], "routes": [{"from": "Hampi", "to": "Nowhere"}]}}
    probs = hs.code_check(_script([sc]), SHEET, GAZ)
    assert any("Atlantis" in p for p in probs[0]) and any("Nowhere" in p for p in probs[0])
    assert any("10-14 minutes" in p for p in probs[-1])          # one scene is far too short


def test_to_chunks_keeps_history_fields_and_never_animates_maps():
    chunks = hs.to_chunks({"scenes": [
        {"section": "act3", "voiceover": "x", "kind": "painting", "visual": "Wide shot of the battle", "animate": True,
         "cast": ["rama_raya"], "facts": ["F1"], "name_card": {"name": "Rama Raya", "role": "Regent"}},
        {"section": "where_when", "voiceover": "y", "kind": "map", "animate": True, "map": {"title": "Deccan"},
         "cast": ["rama_raya"]}]})
    assert chunks[0]["animate"] and chunks[0]["beat"] == "climax" and chunks[0]["name_card"]["name"] == "Rama Raya"
    assert not chunks[1]["animate"] and chunks[1]["cast"] == [] and chunks[1]["scene_kind"] == "map"


def test_history_pilot_keeps_its_ending_past_the_standard_render_limit():
    from services.limits import HISTORY_MAX_SCENES, MAX_SCENES, render_chunks

    chunks = [{"section": "act1"}] * MAX_SCENES + [{"section": "next"}]
    history = {"script": {"history": True, "chunks": chunks}}
    assert render_chunks(history) == chunks
    assert render_chunks({"script": {"chunks": chunks}}) == chunks[:MAX_SCENES]

    history["script"]["chunks"] += [{}] * (HISTORY_MAX_SCENES - len(chunks) + 1)
    with pytest.raises(ValueError, match="render limit"):
        render_chunks(history)


def test_history_subtitles_include_scenes_past_the_standard_limit(monkeypatch, tmp_path):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from services import media, subtitles
    from services.limits import MAX_SCENES

    clips = tmp_path / "clips" / "pilot"
    clips.mkdir(parents=True)
    (clips / f"{MAX_SCENES:02d}.mp4").touch()
    monkeypatch.setattr(subtitles, "MEDIA_ROOT", tmp_path)
    monkeypatch.setattr(subtitles, "db", SimpleNamespace(channels=SimpleNamespace(find_one=AsyncMock(return_value={}))))
    monkeypatch.setattr(media, "ffprobe_duration", lambda path: 8.0)
    chunks = [{} for _ in range(MAX_SCENES)] + [{"voiceover": "The story continues at Saraighat."}]
    story = {"_id": "pilot", "script": {"history": True, "chunks": chunks}}

    layout = asyncio.run(subtitles.scene_layout(story))

    assert [(row["i"], row["text"]) for row in layout] == [(MAX_SCENES, chunks[-1]["voiceover"])]


def test_map_frame_is_16_9_and_fits_every_place():
    box = hm.fit(hm.frame({"center": [76.6, 16.6], "span_km": 300}), [hm.coords({"name": "Ahmadnagar"}),
                                                                       hm.coords({"name": "Hampi"})])
    lon0, lat0, lon1, lat1 = box
    assert lon0 < 74.74 < lon1 and lat0 < 19.09 < lat1 and lat0 < 15.33 < lat1
    with pytest.raises(KeyError):
        hm.coords({"name": "Atlantis"})


def test_cards_render_transparent_full_frames():
    for img in (hc.name_card("Krishnadevaraya", "Emperor", "r. 1509-1529"), hc.stamp("Hampi", "1520"),
                hc.title_card("The City That Vanished"), hc.timeline([(1336, "a"), (1565, "b")], 1),
                hc.credit("Photo: X / Wikimedia Commons, CC BY-SA 4.0")):
        assert img.size == (1920, 1080) and img.mode == "RGBA"
        assert img.getpixel((960, 10))[3] < 255 or img.getpixel((5, 540))[3] < 255   # not an opaque slate


def test_map_labels_are_real_place_names_not_role_words():
    # pilot ep. 1 (owner 2026-11-22: maps "not of professional grade"): "Sultanate", "Target", "The Border" printed
    assert hm.place_labels({"name": "Bijapur", "label": "Sultanate"}) == ("Bijapur", "")
    assert hm.place_labels({"name": "Vijayanagara", "label": "The Target"}) == ("Vijayanagara", "")
    assert hm.place_labels({"name": "Vijayanagara", "label": "City Ruins (12 Miles)"}) == ("Vijayanagara", "")
    assert hm.place_labels({"name": "Hampi", "label": "Vijayanagara"}) == ("Vijayanagara", "")   # verified alias
    assert hm.place_labels({"name": "Talikota"}) == ("Talikota", "")
    assert hm.is_river("Krishna River") and not hm.is_river("Raichur")


def test_script_check_flags_role_word_map_labels():
    from services import history_script as hs
    sheet = {"facts": [{"id": "F1", "fact": "The allies met at Talikota.", "when": "", "where": "Talikota", "who": [],
                        "quote": ""}]}
    scene = {"section": "act2", "voiceover": "The allies met at Talikota.", "facts": ["F1"], "kind": "map",
             "map": {"title": "x", "places": [{"name": "Bijapur", "kind": "city", "label": "Sultanate"},
                                               {"name": "Krishna River", "kind": "site"}]}}
    probs = hs.code_check({"scenes": [scene]}, sheet, hm.GAZETTEER)
    assert any("role word" in p for p in probs.get(0, []))
    assert not any("Krishna River" in p and "coordinates" in p for p in probs.get(0, []))


def test_map_render_one_place_shows_region_and_finished_furniture():
    img = hm.render({"center": list(hm.GAZETTEER["Hampi"]), "span_km": 100},
                    [{"name": "Vijayanagara", "kind": "capital", "label": "Imperial Capital"},
                     {"name": "Tungabhadra River", "kind": "site"}], [], "The Seven Walls", w=960, h=540)
    assert img.size == (960, 540)
    lon0, lat0, lon1, lat1 = hm.fit(hm.frame({"center": list(hm.GAZETTEER["Hampi"]), "span_km": 100}), [])
    assert hm._km_wide((lon0, lat0, lon1, lat1)) < hm.MIN_KM     # the request was tiny; render widened it
    # not blank paper: relief, coast or water give real tonal range
    lo, hi = img.convert("L").getextrema()
    assert hi - lo > 120
