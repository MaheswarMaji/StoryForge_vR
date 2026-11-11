"""Script ↔ visual consistency, checked on the TEXT before anything is drawn (owner 2026-10-26: "the pipeline is fine;
the script and visuals need to be checked for consistency — proper description and details").

Root cause it exists for: Old Yayati's description said both "a thick black upturned moustache and a short trimmed black
beard" and "a long white beard"; the stills drew exactly that — a white-haired king with a black beard. Image checks
can only catch such a thing after the GPU has drawn it; a text check catches it for free.

Checks (each issue: {scene (1-based or None), character, kind, detail, fixed}):
  description   a character's own description contradicts itself (clean-shaven + beard; a hair colour against its age;
                two different ages)
  stage_text    a scene's visual names a hair colour that contradicts the character's age in that scene
                ("Yayati strokes his black beard" in an old-age scene) — auto-fixed in visual/video_prompt only
  stage_cast    a scene's visual says "old X" / "young again" but the cast holds the other age of X
  costume       a scene's visual dresses a character in colours that belong to another of their periods
  unnamed_role  a scene shows a role nobody in the cast plays ("the eldest son", "the queen") — the image model invents
                a stranger or borrows a face; reported so a character can be added
The narration (voiceover) is never touched.
"""
import re

ROLE = re.compile(r"\b(?:the|his|her|their)\s+(eldest|elder|younger|youngest|first|second|other)?\s*"
                  r"(son|sons|daughter|daughters|brother|brothers|sister|sisters|queen|wife|husband|minister|guard|servant|"
                  r"maid|sage|priest|courtier|soldier)s?\b", re.I)


FEMALE_ROLES = {"daughter", "sister", "queen", "wife", "maid"}
MALE_ROLES = {"son", "brother", "husband", "minister", "guard", "priest", "courtier", "soldier", "sage"}


def _name_rx(c: dict) -> str:
    from services.cast_design import _names
    return _names(c)


def description_issues(c: dict) -> list:
    from services import life_stages
    from services.cast_design import age
    d = str(c.get("description") or "")
    out = []
    low = d.lower()
    if re.search(r"clean[- ]shaven", low) and re.search(r"\b(beard|moustache|mustache|goatee|stubble)\b",
                                                         re.sub(r"clean[- ]shaven[^,.;]*", "", low)):
        if not re.search(r"\bno (beard|moustache)", low):
            out.append("says clean-shaven and also describes a beard/moustache")
    st = c.get("stage") or (life_stages.stage_of(age(c)) if age(c) is not None else "")
    bad = life_stages.contradictions(d, st) if st else []  # no stated age: a white-haired ghost is not a contradiction
    if bad:
        out.append(f"hair colour {bad} contradicts the {st.split('_')[0]} age")
    ages = set(re.findall(r"\b(\d{1,3})\s*(?:years?|yrs?)[\s-]*old", low))
    if len(ages) > 1:
        out.append(f"gives more than one age {sorted(ages)}")
    return out


SUBJECT_VERBS = (r"is|was|stands|stood|sits|sat|walks|looks|gazes|holds|kneels|bows|says|speaks|smiles|weeps|cries|runs|"
                 r"rides|presents|presenting|examines|examining|gazing|negotiates|negotiating|mediates|mediating|"
                 r"imprisoned|addresses|addressing|riding|sitting|standing|looking|holding|kneeling|bowing|whispers|"
                 r"whispering|accuses|accusing|watches|watching|seeks|seeking|appears|appearing|materializes|raises|"
                 r"raising|pulls|pulling|gently|successfully|dramatically|urgently|slowly|turns|turning|enters|entering|"
                 r"embraces|embracing|blesses|blessing|fights|fighting|prays|praying|meditates|meditating|teaches|"
                 r"teaching|listens|listening|points|pointing|reaches|reaching|calms|calming|touches|touching|returns|"
                 r"returning|arrives|arriving|leaves|leaving|offers|offering|receives|receiving|smiling|weeping|crying")


def _unknown_names(story: dict, chunks: list) -> dict:
    """{name: [scene numbers]} — a capitalised name acting as a person in the visuals that no character answers to
    (Hemu 2026-10-26: the prince was "Veer" in 25 visuals while every character was named "Hemu")."""
    from services import character_library
    known = set()
    for c in story.get("characters") or []:
        for n in [c.get("name"), c.get("id"), *(c.get("aliases") or [])]:
            for w in re.split(r"[^A-Za-z]+", str(n or "")):
                if len(w) > 2:
                    known.add(character_library.canon(w))
                    # "Bana" and "Banasura" are one asura (Usha 2026-11-12: the script's Banasura was "not a character")
                    stem = w[:-5] if w.lower().endswith("asura") and len(w) > 7 else w
                    known.update({character_library.canon(stem), character_library.canon(stem + "asura")})
    seen = {}
    for i, ch in enumerate(chunks or []):
        text = f"{ch.get('visual') or ''} {ch.get('video_prompt') or ''}" if isinstance(ch, dict) else ""
        for m in re.finditer(rf"\b([A-Z][a-z]{{2,}})\b(?=,?\s+(?:{SUBJECT_VERBS}|an? old|now|older)\b)", text):
            w = m.group(1)
            if w in ("The", "His", "Her", "Their", "Close", "Wide", "Low", "High", "Split", "Young", "Old", "Divine", "Golden",
                     "Lord", "King", "Queen", "Prince", "Princess", "Sage", "God", "Goddess", "Dawn", "Night", "Then"):
                continue
            if character_library.canon(w) not in known:
                seen.setdefault(w, set()).add(i + 1)
    return {k: sorted(v) for k, v in seen.items()}


def check(story: dict, chunks: list, fix: bool = True) -> list:
    """Issues (see module doc). Each has "blocking": True for defects that must stop an autopilot script — two
    characters with one name, or a name that plays a main part (3+ scenes) without being a character."""
    from services import character_library, life_stages
    chars = [c for c in story.get("characters") or [] if isinstance(c, dict)]
    by = {c.get("id"): c for c in chars}
    issues = []
    # one name, several characters (not the same person at another age)
    groups = {}
    for c in chars:
        if not c.get("age_of"):
            groups.setdefault(character_library.canon(c.get("name")), []).append(c)
    for k, cs in groups.items():
        if k and len(cs) > 1:
            issues.append({"scene": None, "character": [c.get("id") for c in cs], "kind": "name_collision", "blocking": True,
                           "detail": f"{len(cs)} characters are all called {cs[0].get('name')!r}: {[c.get('id') for c in cs]}",
                           "fixed": False})
    for name, scenes in _unknown_names(story, chunks).items():
        issues.append({"scene": scenes[0], "character": None, "kind": "unknown_name", "blocking": len(scenes) >= 3,
                       "detail": f"{name!r} acts in scenes {scenes} but is not a character", "fixed": False})
    for c in chars:
        for d in description_issues(c):
            issues.append({"scene": None, "character": c.get("id"), "kind": "description", "detail": d, "fixed": False})
    for i, ch in enumerate(chunks or []):
        if not isinstance(ch, dict):
            continue
        cast = [by[x] for x in ch.get("cast") or [] if x in by]
        for field in ("visual", "video_prompt"):
            text = str(ch.get(field) or "")
            if not text:
                continue
            for c in cast:
                st = (c.get("stage") or "").split("_")[0]
                n = _name_rx(by.get(c.get("age_of"), c)) if c.get("age_of") else _name_rx(c)
                if not st or not n:
                    continue
                # hair words near this character's name, against the age he/she has in this scene
                for m in re.finditer(rf"\b(?:{n})\b[^.;]{{0,70}}", text, re.I):
                    bad = life_stages.contradictions(m.group(0), st)
                    if bad:
                        new = text[:m.start()] + life_stages.recolour_hair(m.group(0), st) + text[m.end():]
                        issues.append({"scene": i + 1, "character": c.get("id"), "kind": "stage_text",
                                       "detail": f"{field}: {bad} in a {st} scene", "fixed": fix})
                        if fix:
                            ch[field] = text = new
        vis = f"{ch.get('visual') or ''} {ch.get('video_prompt') or ''}"
        # the text asks for an age the cast does not hold
        for c in chars:
            if c.get("age_of"):
                continue
            fam = [x for x in chars if x.get("age_of") == c.get("id")]
            if not fam:
                continue
            ids = set(ch.get("cast") or [])
            cue = life_stages._cues(c, vis, chars)
            from services.cast_design import age as _age
            b_stage = life_stages.stage_of(_age(c) if _age(c) is not None else life_stages.implied_age(c))
            if cue == "youth" and b_stage in ("youth", "adult"):
                cue = "base"  # "young Yayati" = his own portrait (same rule as the planner)
            if cue and cue != "base" and c.get("id") in ids:
                issues.append({"scene": i + 1, "character": c.get("id"), "kind": "stage_cast",
                               "detail": f"text says {cue} but the cast holds {c.get('name')} at their base age",
                               "fixed": False})
            if cue == "base" and any(x.get("id") in ids for x in fam) and c.get("id") not in ids:
                issues.append({"scene": i + 1, "character": c.get("id"), "kind": "stage_cast",
                               "detail": "text says young again but the cast holds an older self", "fixed": False})
        # costume colours that belong to another period of the same person
        for c in cast:
            base = by.get(c.get("age_of")) or c
            fam = [base] + [x for x in chars if x.get("age_of") == base.get("id")]
            mine = life_stages._colours_in(str(c.get("costume") or c.get("description") or ""))
            n = _name_rx(base)
            if not n or len(fam) < 2:
                continue
            for m in re.finditer(rf"\b(?:{n})\b[^.;]{{0,60}}\b(?:wearing|in|dressed in|robed in)\s+([\w\s-]{{3,40}})", vis, re.I):
                said = life_stages._colours_in(m.group(1))
                other = set().union(*[life_stages._colours_in(str(x.get("costume") or x.get("description") or ""))
                                      for x in fam if x is not c])
                if said and not (said & mine) and said & other:
                    issues.append({"scene": i + 1, "character": c.get("id"), "kind": "costume",
                                   "detail": f"dressed in {sorted(said)}, the colours of another period", "fixed": False})
        # roles nobody in the cast plays
        names = " ".join(f"{c.get('name')} {' '.join(c.get('aliases') or [])}" for c in cast).lower()
        from services import scene_direction
        named = set(scene_direction.mentioned(story, str(ch.get("visual") or "")))
        unnamed_cast = [c for c in cast if c.get("id") not in named and (c.get("age_of") not in named)]
        if unnamed_cast:
            continue  # "Manu embraces his daughter" with Devahuti in the cast: the role is a cast member
        from services.cast_design import gender as _g
        named_g = {_g(by[x]) for x in named if x in by}
        for m in ROLE.finditer(str(ch.get("visual") or "")):
            word = m.group(2).lower().rstrip("s")
            want = "f" if word in FEMALE_ROLES else "m" if word in MALE_ROLES else ""
            if want and want in named_g:
                continue  # "Manu embraces his daughter Devahuti": the relative is named in the same line
            if re.search(r"\b(close-up|close up|closeup)\b", str(ch.get("visual") or ""), re.I) or \
                    re.search(rf"\b(?:toward|towards|thinks? of|remember\w*|missing|longs? for)\s+(?:his|her|their)\s+{word}",
                              str(ch.get("visual") or ""), re.I):
                continue  # off-screen relative
            if word not in names and not any(word in str(c.get("description") or "").lower() for c in cast):
                issues.append({"scene": i + 1, "character": None, "kind": "unnamed_role",
                               "detail": f"'{m.group(0)}' is shown but no cast member plays them", "fixed": False})
    return issues


PLACE_AFTER = r"\s+(?:river|lake|sarovar|sarovara|temple|mountain|mount|forest|city|kingdom|palace|ashram|ashrama|bank|banks|valley|ghat|tirtha|kund|dham|peak|cave)\b"
GENERIC = re.compile(r"^(?:the|a|an)\s|\b(?:priest|villager|merchant|soldier|guard|servant|teacher|mother|father|man|woman|"
                     r"boy|girl|king|queen|prince|princess|sage|brahmin|hermit|demon|ghost|crowd|people)\b", re.I)


async def adopt_library(story: dict, chunks: list, write: bool = True) -> list:
    """Named figures a scene shows that are not characters of the story but ARE in the STANDARD library (Rama, Krishna,
    Narada…) join the story with their library portrait and that scene's cast — never a newly drawn face (2026-10-26:
    Chitraketu's closing "radiant image of Lord Rama" had an empty cast). Precision rules, from the first dry run:
    the story's own names are masked first ("Baby Kapila" is not Lord Kapila), places are skipped ("Sarasvati river"),
    and generic roles and other stories' people are never adopted. Returns the names added."""
    from db import db
    from services import character_library
    chars = story.setdefault("characters", [])
    have = set().union(*[character_library.keys(c) for c in chars]) if chars else set()
    lib = [l for l in await character_library.list_for("standard") if not l.get("duplicate_of")
           and not GENERIC.search(str(l.get("name") or ""))]
    style = (story.get("render") or {}).get("art_style") or ""
    refs = dict(story.get("library_refs") or {})
    added = []
    for i, ch in enumerate(chunks or []):
        if not isinstance(ch, dict):
            continue
        text = f"{ch.get('visual') or ''} {ch.get('video_prompt') or ''}"
        for c in chars:  # mask the story's own names, longest first
            for n in sorted({str(c.get("name") or ""), *(c.get("aliases") or [])}, key=len, reverse=True):
                if len(n) > 2:
                    text = re.sub(rf"\b{re.escape(n)}\b", " ", text, flags=re.I)
        # (?![-\w]): "Brahma-danda" / "Shiva-linga" are things, not Brahma or Shiva
        for m in re.finditer(r"(?<![-\w])(?:(?:Lord|Sage|Goddess|God|Devi|Rishi|Muni|Devarshi|Maharishi)\s+)?([A-Z][a-z]{2,})(?![-\w])(?!['’]s\s+(?:river|lake))", text):
            if re.match(PLACE_AFTER, text[m.end():], re.I):
                continue
            k = character_library.canon(m.group(1))
            if not k or k in have:
                continue
            hit = next((l for l in lib if k == character_library.canon(l.get("name"))), None)  # primary name only
            if not hit:
                continue
            cid = re.sub(r"[^a-z0-9_]+", "_", hit["name"].lower()).strip("_")
            if cid not in {c.get("id") for c in chars}:
                chars.append({"id": cid, "name": hit["name"], "description": hit.get("description", ""),
                              "aliases": hit.get("aliases") or [], "library_id": hit["_id"]})
                p = character_library.portrait_for(hit, style)
                if p:
                    refs[cid] = p
                added.append(f"{hit['name']} (scene {i + 1})")
            have |= character_library.keys(hit)
            if cid not in (ch.get("cast") or []):
                ch["cast"] = list(ch.get("cast") or []) + [cid]
    if added and write:
        story["library_refs"] = refs
        await db.stories.update_one({"_id": story["_id"]}, {"$set": {"characters": chars, "library_refs": refs,
                                                                     "script.chunks": story["script"]["chunks"]}})
    return added
