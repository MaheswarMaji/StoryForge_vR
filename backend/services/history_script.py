"""Ages of India episode scripts (plan sections 2, 4, 5): written ONLY from the episode's facts sheet
(services/history_research) and checked before anything is drawn.

write(episode, sheet)  Gemini Flash (services/gemini_text) writes ~12 minutes of scenes in the plan's structure. Each
                       scene names the facts it relies on and what the screen shows:
                         kind      painting | map | photo   (a painting may be animated: "animate": true)
                         visual    one frozen moment, framing first, cast named (paintings)
                         map       {"title", "places": [{"name", "kind", "label"}], "routes": [{"from", "to"}]}
                         photo     a Wikimedia Commons search ("Vittala temple stone chariot Hampi")
                         name_card {"name", "role", "dates"} the first time a person appears
                         stamp     {"place", "year"} at a jump in time or place
check(script, sheet)   code checks + an independent model read; returns problems per scene (empty = passes):
                         every scene cites existing facts; every year and number it says is in its facts; names are
                         people/places of the facts; no communal framing, no gore, no drawn prophets / Gurus /
                         deities; map places have verified coordinates; length 10-14 minutes
fix(...)               one targeted rewrite of the failing scenes, then check again — a script that still fails is
                       not drawn (story stays with its problems listed)
create_story(...)      the story for the render pipeline (imported_verbatim: the mythology rewriting steps skip it)"""
import json
import re

from db import db
from models import utcnow

SECTIONS = ["cold_open", "promise", "where_when", "act1", "act2", "act3", "legacy", "next"]
BEAT = {"cold_open": "hook", "promise": "hook", "where_when": "story", "act1": "story", "act2": "action",
        "act3": "climax", "legacy": "lesson", "next": "lesson"}
WPM = 140

WRITER_SYSTEM = (
    "You write English history documentary episodes for the YouTube channel 'Ages of India' — told like a film, checked "
    "like a textbook. You may state ONLY what the FACTS SHEET supports, and every scene lists the fact ids it relies on. "
    "Never invent a date, number, name, quotation or event. Legends are introduced as legends ('According to legend…', "
    "'the chronicler Nuniz claims…'); disputed points are said to be disputed. Neutral language always: rulers, "
    "kingdoms, armies and alliances — never 'Hindus' against 'Muslims', never modern politics. Battles are shown as "
    "armies, smoke, fire and aftermath — no gore. Prophets, Sikh Gurus and deities are never drawn as people. Spoken "
    "English, sentences of at most 22 words, active voice, dates as people say them ('fifteen sixty-five'). No filler "
    "('in this video', 'let's dive in'), no greetings, no channel name. Return JSON only.")

COMMUNAL = re.compile(r"\b(hindus?|muslims?|muhammadans?|musalmans?|mohammedans?|infidels?|kafirs?|islamic forces|"
                      r"hindu (?:kingdom|empire|forces|army|ruler)s?|muslim (?:kingdom|empire|forces|army|ruler|invaders?)s?|"
                      r"jihad|holy war)\b", re.I)
GORE = re.compile(r"\b(blood(?:y|ied|bath)?|gore|beheaded|decapitat\w*|severed|disembowel\w*|impaled|torture\w*|"
                  r"mutilat\w*|corpses?|massacred? (?:of )?(?:women|children))\b", re.I)
DEPICT = re.compile(r"\b(prophet muhammad|the prophet|guru nanak|guru gobind|guru arjan|guru tegh|lord (?:vishnu|shiva|"
                    r"krishna|rama)|goddess)\b", re.I)


def _rows(res, key: str) -> list:
    """Gemini answers either {key: [...]} or the bare list (2026-11-21: AttributeError 'list' … 'get' lost a fix round)."""
    if isinstance(res, list):
        return res
    if isinstance(res, dict):
        v = res.get(key)
        return v if isinstance(v, list) else []
    return []


def _wordcount(text: str) -> int:
    return len(str(text or "").split())


def _fact_text(sheet: dict, ids: list) -> str:
    by = {f["id"]: f for f in sheet.get("facts") or []}
    return " ".join(f"{by[i].get('fact', '')} {by[i].get('when', '')} {by[i].get('where', '')} "
                    f"{' '.join(by[i].get('who') or []) if isinstance(by[i].get('who'), list) else by[i].get('who', '')} "
                    f"{by[i].get('quote', '')}" for i in ids if i in by)


NUM_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
             "eleven": 11, "twelve": 12, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100,
             "thousand": 1000}


def _numbers(text: str) -> set:
    """Digits a sentence states (years, counts); spoken years like 'fifteen sixty-five' are checked through the
    scene's 'years' field, which the writer must fill with the digits it speaks."""
    return {int(n.replace(",", "")) for n in re.findall(r"\b\d[\d,]*\b", text) if n.replace(",", "").isdigit()}


def code_check(script: dict, sheet: dict, gazetteer: dict) -> dict:
    """{scene index: [problems]} from code rules; key -1 = whole-script problems."""
    from services.limits import HISTORY_MAX_SCENES

    ids = {f["id"] for f in sheet.get("facts") or []}
    probs = {}
    scenes = script.get("scenes") or []
    words = sum(_wordcount(s.get("voiceover")) for s in scenes)
    minutes = words / WPM
    if not 9.5 <= minutes <= 14.5:
        probs[-1] = [f"length {minutes:.1f} min ({words} words) — the episode must be 10-14 minutes"]
    if len(scenes) > HISTORY_MAX_SCENES:
        probs.setdefault(-1, []).append(f"{len(scenes)} scenes exceeds the {HISTORY_MAX_SCENES}-scene render limit")
    for i, s in enumerate(scenes):
        p = []
        vo = str(s.get("voiceover") or "")
        cited = [f for f in (s.get("facts") or []) if f in ids]
        if not cited:
            p.append("cites no fact from the facts sheet")
        if s.get("facts") and len(cited) < len(s["facts"]):
            p.append(f"cites unknown fact ids {sorted(set(s['facts']) - ids)}")
        support = _fact_text(sheet, cited)
        for n in _numbers(vo) | {int(y) for y in (s.get("years") or []) if str(y).isdigit()}:
            if str(n) not in support.replace(",", ""):
                p.append(f"states {n}, which its facts do not contain")
        if COMMUNAL.search(vo) or COMMUNAL.search(str(s.get("visual") or "")):
            p.append(f"communal framing ('{COMMUNAL.search(vo + ' ' + str(s.get('visual') or '')).group(0)}') — use "
                     "rulers, kingdoms, armies")
        if GORE.search(vo) or GORE.search(str(s.get("visual") or "")):
            p.append(f"gore ('{GORE.search(vo + ' ' + str(s.get('visual') or '')).group(0)}')")
        if s.get("kind") == "painting" and DEPICT.search(str(s.get("visual") or "")):
            p.append("draws a prophet / Guru / deity as a person — use symbols or architecture")
        if len(vo) > 0 and max((_wordcount(x) for x in re.split(r"[.!?]", vo)), default=0) > 26:
            p.append("a sentence longer than 22 words")
        if _wordcount(vo) > 34:
            p.append(f"{_wordcount(vo)} words — a scene speaks at most ~30 words (6-12 seconds)")
        if s.get("kind") == "map":
            from services.history_maps import GENERIC, is_river
            for pl in (s.get("map") or {}).get("places") or []:
                if pl.get("name") not in gazetteer and not ("lon" in pl and "lat" in pl) and not is_river(pl.get("name")):
                    p.append(f"map place {pl.get('name')!r} has no verified coordinates")
                if pl.get("label") and pl["label"] != pl.get("name") and pl["label"] not in gazetteer \
                        and GENERIC.search(str(pl["label"])):
                    p.append(f"map label {pl['label']!r} is a role word, not a place name — label it "
                             f"{pl.get('name')!r} (a map always names the place)")
            for r in (s.get("map") or {}).get("routes") or []:
                for end in (r.get("from"), r.get("to")):
                    if isinstance(end, str) and end not in gazetteer:
                        p.append(f"map route end {end!r} has no verified coordinates")
        if s.get("kind") == "photo" and not str(s.get("photo") or "").strip():
            p.append("photo scene without a search")
        if s.get("section") not in SECTIONS:
            p.append(f"unknown section {s.get('section')!r}")
        if p:
            probs[i] = p
    order = [SECTIONS.index(s.get("section")) for s in scenes if s.get("section") in SECTIONS]
    if order != sorted(order):
        probs.setdefault(-1, []).append("sections out of order")
    return probs


CHECK_SYSTEM = ("You are the fact checker of a history documentary. For each scene, compare its narration with the "
                "facts it cites. A scene fails when it states something those facts do not support (a different date, "
                "number, name, cause, motive or event), presents a legend or disputed point as plain fact, or "
                "exaggerates. Wording may differ; meaning may not. Return JSON only.")


async def model_check(script: dict, sheet: dict) -> dict:
    """{scene index: [problem]} from an independent Gemini read (scenes in groups of 30)."""
    from services import gemini_text
    by = {f["id"]: f for f in sheet.get("facts") or []}
    scenes = script.get("scenes") or []
    out = {}
    for k in range(0, len(scenes), 30):
        rows = [{"scene": i, "narration": s.get("voiceover"),
                 "facts": [{"id": f, "fact": by[f].get("fact"), "quote": by[f].get("quote"), "kind": by[f].get("kind")}
                           for f in s.get("facts") or [] if f in by]}
                for i, s in enumerate(scenes[k:k + 30], start=k)]
        res = await gemini_text.json_call("history-check", CHECK_SYSTEM,
                                          f"SCENES:\n{json.dumps(rows, ensure_ascii=False)}\n\n"
                                          'Return {"fails": [{"scene": 3, "problem": "says 1556; fact F12 says 1565"}]}')
        for row in _rows(res, "fails"):
            if isinstance(row, dict) and isinstance(row.get("scene"), int) and row.get("problem"):
                out.setdefault(row["scene"], []).append(f"fact check: {str(row['problem'])[:200]}")
    return out


def _facts_block(sheet: dict) -> str:
    return "\n".join(f"{f['id']} [{f.get('kind', 'fact')}] {f.get('fact')} (when: {f.get('when') or '-'}; where: "
                     f"{f.get('where') or '-'})" for f in sheet.get("facts") or [])


SCENE_SPEC = (
    'Return {"title": "...", "characters": [{"id": "krishnadevaraya", "name": "Krishnadevaraya", "gender": "male", '
    '"age": "adult", "description": "period-accurate look: face, beard, turban/crown, clothing, jewellery, in 40 words"}], '
    '"scenes": [{"section": "cold_open|promise|where_when|act1|act2|act3|legacy|next", "voiceover": "1-2 sentences, '
    'max 30 words", "facts": ["F3"], "years": [1565], "kind": "painting|map|photo", "visual": "for a painting: ONE '
    'frozen moment, start with the framing (Close-up / Medium shot / Wide shot), name every character shown, '
    'period-accurate costume and architecture", "cast": ["character ids shown"], "animate": false, "emotion": "", '
    '"map": {"title": "The Deccan, 1565", "places": [{"name": "Hampi", "kind": "capital|city|battle|site", '
    '"label": "Vijayanagara"}], "routes": [{"from": "Bijapur", "to": "Talikota"}]} (label = the place\'s own name as '
    'people then knew it — never a role like Capital, Sultanate, Target or The Border; a river is a place named '
    '\'Krishna River\'), "photo": "Wikimedia search words", '
    '"name_card": {"name": "", "role": "", "dates": ""}, "stamp": {"place": "", "year": ""}}]}\n'
    "Fill map only for kind=map, photo only for kind=photo; name_card only the first time a person appears; stamp "
    "only at a jump in time or place; years = every year the narration speaks, as digits.")


SECTION_PLAN = [  # (section, purpose, share of the spoken words) — plan section 4, a 12-minute episode
    ("cold_open", "the most dramatic moment or paradox of the story, present tense, 0:00-0:20", 0.03),
    ("promise", "what the viewer will understand by the end, 0:20-0:40", 0.03),
    ("where_when", "place, date, the 2-4 main people; at least two map scenes, 0:40-2:00", 0.11),
    ("act1", "the rise, ending on an open question, 2:00-5:00", 0.25),
    ("act2", "the conflict, a re-hook about every 90 seconds, 5:00-8:30", 0.29),
    ("act3", "the turning point — the most vivid scenes; animate about one in three, 8:30-10:30", 0.17),
    ("legacy", "what it changed and what survives today: photo scenes of the real sites, 10:30-11:40", 0.10),
    ("next", "one line pointing to the next episode of the series, 11:40-12:00", 0.02),
]
YEAR_RULE = ("Every year or number the narration says must appear in the date or text of a fact the scene cites — cite "
             "that fact; list the spoken years as digits in 'years'.")


async def plan(episode: dict, sheet: dict, minutes: float) -> dict:
    """Title, characters and, per section, the beats with their fact ids."""
    from services import gemini_text
    prompt = (f"EPISODE: {episode['title']} (about {minutes:.0f} minutes)\nSECTIONS: "
              + "; ".join(f"{s} = {why}" for s, why, _ in SECTION_PLAN)
              + f"\n\nFACTS SHEET:\n{_facts_block(sheet)}\n\n"
              'Plan the episode. Return {"title": "max 70 characters, paradox or superlative first", '
              '"characters": [{"id": "krishnadevaraya", "name": "Krishnadevaraya", "gender": "male", "age": "adult", '
              '"description": "period-accurate look in 40 words"}], "sections": [{"section": "act1", "beats": '
              '[{"beat": "what happens, one sentence", "facts": ["F12", "F14"]}]}]} — every beat cites the facts it '
              "tells; use as many of the facts as the story needs; characters only real people of the facts.")
    return await gemini_text.json_call("history-script", WRITER_SYSTEM, prompt, temperature=0.5)


async def write(episode: dict, sheet: dict, gazetteer: dict, minutes: float = 12.0) -> dict:
    """Plan, then each section on its own word budget (one long request came back at 5 of 12 minutes)."""
    from services import gemini_text
    p = await plan(episode, sheet, minutes)
    p = p if isinstance(p, dict) else {}
    beats = {s.get("section"): s.get("beats") or [] for s in _rows(p, "sections") if isinstance(s, dict)}
    chars = _rows(p, "characters")
    total = minutes * WPM
    scenes = []
    for section, why, share in SECTION_PLAN:
        words = max(25, int(total * share))
        n_scenes = max(1, round(words / 21))
        so_far = [s.get("voiceover") for s in scenes][-12:]
        prompt = (f"EPISODE: {episode['title']} — SECTION {section}: {why}.\n"
                  f"WRITE about {words} spoken words in about {n_scenes} scenes (each 1-2 sentences, max 30 words).\n"
                  f"BEATS FOR THIS SECTION: {json.dumps(beats.get(section) or [], ensure_ascii=False)}\n"
                  f"CHARACTERS (ids for 'cast'): {json.dumps([{k: c.get(k) for k in ('id', 'name')} for c in chars])}\n"
                  f"THE STORY SO FAR (last lines): {json.dumps(so_far, ensure_ascii=False)}\n"
                  "SCENE MIX for the whole episode: about 60% paintings, 12-15% maps, 10-12% photos of real sites; "
                  f"animate about 20% of paintings (mostly act3). {YEAR_RULE}\n"
                  f"MAP PLACES must be from this verified list: {', '.join(sorted(gazetteer))}\n\n"
                  f"FACTS SHEET:\n{_facts_block(sheet)}\n\n{SCENE_SPEC}\nReturn only this section's scenes (the "
                  'same JSON with "scenes"; "title" and "characters" may be omitted).')
        res = await gemini_text.json_call("history-script", WRITER_SYSTEM, prompt, temperature=0.6)
        for sc in _rows(res, "scenes"):
            if isinstance(sc, dict) and str(sc.get("voiceover") or "").strip():
                scenes.append({**sc, "section": section})
        print(f"[history-script] episode {episode['n']} {section}: {sum(1 for s in scenes if s['section'] == section)} "
              f"scenes", flush=True)
    return {"title": p.get("title") or episode["title"], "characters": chars, "scenes": scenes, "plan": p}


async def fix(script: dict, sheet: dict, problems: dict, gazetteer: dict) -> dict:
    """One targeted rewrite of the failing scenes only; the rest stays as written."""
    from services import gemini_text
    bad = {i: p for i, p in problems.items() if i >= 0}
    rows = [{"scene": i, **script["scenes"][i], "problems": p} for i, p in sorted(bad.items())]
    whole = problems.get(-1) or []
    prompt = (f"FACTS SHEET:\n{_facts_block(sheet)}\n\nThese scenes failed the checks. Rewrite each to fix exactly its "
              f"problems, keeping its place in the story, its section and its kind. Verified map places: "
              f"{', '.join(sorted(gazetteer))}. {YEAR_RULE}\n" + (f"Whole-script problems to fix too: {whole}\n" if whole else "")
              + f"SCENES:\n{json.dumps(rows, ensure_ascii=False)}\n\n"
              'Return {"scenes": [{"scene": 3, ...the full corrected scene, same fields...}]'
              + (', "add_scenes": [{"after": 40, ...full scene...}]' if whole else "") + "}")
    res = await gemini_text.json_call("history-script", WRITER_SYSTEM, prompt, temperature=0.4)
    scenes = list(script["scenes"])
    for row in _rows(res, "scenes"):
        if isinstance(row, dict) and isinstance(row.get("scene"), int) and 0 <= row["scene"] < len(scenes):
            scenes[row["scene"]] = {k: v for k, v in row.items() if k != "scene"}
    for row in sorted((x for x in _rows(res, "add_scenes") if isinstance(x, dict)), key=lambda r: -int(r.get("after", 0))):
        if isinstance(row, dict) and isinstance(row.get("after"), int):
            scenes.insert(row["after"] + 1, {k: v for k, v in row.items() if k != "after"})
    return {**script, "scenes": scenes}


async def check(script: dict, sheet: dict, gazetteer: dict) -> dict:
    probs = code_check(script, sheet, gazetteer)
    try:
        for i, p in (await model_check(script, sheet)).items():
            probs.setdefault(i, []).extend(p)
    except Exception as e:  # the independent read is required: a script it could not read is not passed
        probs.setdefault(-1, []).append(f"fact-check model unavailable: {str(e)[:120]}")
    return probs


async def write_checked(episode: dict, sheet: dict, rounds: int = 2, draft_path=None) -> tuple:
    """(script, problems) — problems empty when the script passed. draft_path: the written script is saved there
    before checking (and after every fix round), so a failure later never loses ~10 slow model requests."""
    from pathlib import Path
    from services.history_maps import GAZETTEER
    script = None
    if draft_path and Path(draft_path).exists():
        script = json.loads(Path(draft_path).read_text()).get("script")
    if not script:
        script = await write(episode, sheet, GAZETTEER)

    def save(probs=None):
        if draft_path:
            Path(draft_path).write_text(json.dumps({"script": script, "problems": {str(k): v for k, v in (probs or {}).items()}},
                                                   ensure_ascii=False, indent=1))
    save()
    probs = await check(script, sheet, GAZETTEER)
    for _ in range(rounds):
        if not probs:
            break
        print(f"[history-script] episode {episode['n']}: {len(probs)} scene(s) with problems — fixing", flush=True)
        script = await fix(script, sheet, probs, GAZETTEER)
        probs = await check(script, sheet, GAZETTEER)
        save(probs)
    save(probs)
    return script, probs


def to_chunks(script: dict) -> list:
    """Scenes in the render pipeline's chunk format (extra history fields kept on each chunk)."""
    chunks = []
    for s in script.get("scenes") or []:
        kind = s.get("kind") or "painting"
        visual = s.get("visual") or (f"Map: {(s.get('map') or {}).get('title', '')}" if kind == "map"
                                     else f"Photograph: {s.get('photo', '')}")
        chunks.append({
            "voiceover": s.get("voiceover", ""), "visual": visual, "image_prompt": visual, "beat": BEAT.get(s.get("section"), "story"),
            "section": s.get("section"), "cast": s.get("cast") or [] if kind == "painting" else [],
            "emotion": s.get("emotion") or "", "facts": s.get("facts") or [], "years": s.get("years") or [],
            "scene_kind": kind, "map": s.get("map") if kind == "map" else None,
            "photo": s.get("photo") if kind == "photo" else None, "animate": bool(s.get("animate")) and kind == "painting",
            "name_card": s.get("name_card") if (s.get("name_card") or {}).get("name") else None,
            "stamp": s.get("stamp") if (s.get("stamp") or {}).get("place") else None,
            "camera": "static" if kind == "map" else ("zoom_in" if kind == "photo" else ""),
        })
    return chunks


async def create_story(episode: dict, script: dict, sheet: dict, problems: dict, channel_id: str, owner_id: str) -> str:
    from models import Story
    chunks = to_chunks(script)
    chars = [{"id": c["id"], "name": c["name"], "description": c.get("description", ""), "gender": c.get("gender"),
              "age": c.get("age")} for c in script.get("characters") or [] if c.get("id")]
    ok = not problems
    story = Story(book_id=f"history-ep{episode['n']}", channel_id=channel_id, owner_id=owner_id,
                  title_hindi="", title_english=script.get("title") or episode["title"], source="Ages of India research",
                  category="Ages of India — history storytelling", target_seconds=720, mode="clip",
                  render={"art_style": "", "transition": "dissolve", "sfx": "auto", "motion": "parallax",
                          "finish": "cinematic"},
                  template="history_episode", source_text=episode["title"], emotional_tone="documentary",
                  target_audience="English-speaking Indians and world history fans", visual_style="", estimated_length="720s",
                  status="script_ready" if ok else "needs_rework",
                  stage="Script checked against the facts sheet" if ok else f"Script problems: {len(problems)} scene(s)",
                  script={"chunks": chunks, "imported_verbatim": True, "history": True, "episode": episode["n"]},
                  characters=chars, character_sheet={})
    doc = story.to_mongo()
    doc.update({"research": sheet, "script_problems": {str(k): v for k, v in problems.items()},
                "clip_scenes": [i for i, c in enumerate(chunks) if c["animate"]], "history_episode": episode["n"],
                "language": "en", "created_at": utcnow()})
    await db.stories.insert_one(doc)
    return story.id
