"""Per-scene character direction (owner review 2026-10-21: "character consistency is failing … additional character in
some scenes … Ganesha's ayudhs in hand getting changed … include character details in each segment").

The script writer's scene prompts are one thin line ("Ganesha playing with his parents"), so the image model improvised:
an extra Parvati, Ganesha with two arms instead of four, objects moving between hands, everyone standing in a row.
Every image, motion and edit prompt now carries an explicit direction built from the character bible:
  * exactly N figures, named, each with a POSITION (left / centre / right …) — "no other people"
  * each visible character's SIGNATURE: head type, skin, number of arms, what the hands hold, key costume colours
Deterministic (no LLM), so it is identical for every scene of the story.
"""
import re

EXTRAS = re.compile(r"\b(crowd|people|villagers|army|armies|soldiers|devotees|courtiers|sons|princes|warriors|guards|"
                    r"children|attendants|sages|rishis|followers|citizens|audience|gods|devas|asuras|demons|guests|"
                    r"priests|brahmins|kings|queens|ministers|family|court|hall|assembly|sabha|sacrifice|yajna|yagna|"
                    r"ceremony|feast|wedding|festival|market|bazaar|procession|palace|temple|battle|battlefield|city|"
                    r"town|village)\b", re.I)
# one roster entry that stands for several people ("A starving Brahmin family", "the Pandava brothers")
GROUP = re.compile(r"\b(family|brothers|sisters|sons|daughters|army|soldiers|group|couple|parents|villagers|people|crowd|"
                   r"sages|rishis|warriors|princes|children|attendants|devotees|twins|gang|band|troop)\b", re.I)
# a pure animal (not a human-bodied figure such as Ganesha or Hanuman)
ANIMAL = re.compile(r"\b(mongoose|peacock|swan|mouse|rat|snake|serpent|cobra|deer|cow|bull|horse|elephant|tiger|lion|"
                    r"bird|eagle|vulture|crow|parrot|dog|monkey|fish|tortoise|turtle|boar|jackal|wolf|bear)\b", re.I)


def is_group(c: dict) -> bool:
    return bool(GROUP.search(f"{c.get('name', '')} {c.get('id', '')}"))


def is_animal(c: dict) -> bool:
    d = f"{c.get('name', '')} {c.get('description', '')}".lower()
    return bool(ANIMAL.search(f"{c.get('name', '')} {c.get('id', '')}")) and not re.search(r"human body|human face|man\b|woman", d)
POSITIONS = {1: ["in the centre"], 2: ["on the left", "on the right"], 3: ["on the left", "in the centre", "on the right"],
             4: ["far left", "left of centre", "right of centre", "far right"]}


def signature(c: dict, limit: int = 260) -> str:
    """The character's fixed visual identity, from the bible, without the leading name."""
    d = str(c.get("description") or "").strip()
    d = re.sub(rf"^{re.escape(str(c.get('name') or ''))}\s*[:\-–—]\s*", "", d, flags=re.I)
    if len(d) > limit:  # cut at a clause boundary
        cut = max(d.rfind(",", 0, limit), d.rfind(";", 0, limit))
        d = d[:cut if cut > limit // 2 else limit]
    return d.strip(" ,;.")


def arms_of(c: dict) -> int:
    m = re.search(r"\b(two|four|six|eight|ten|twenty|2|4|6|8|10|20)\s+(arms|hands)\b", str(c.get("description") or ""), re.I)
    words = {"two": 2, "four": 4, "six": 6, "eight": 8, "ten": 10, "twenty": 20}
    return int(words.get(m.group(1).lower(), m.group(1))) if m else 0


def cast_chars(story: dict, chunk: dict) -> list:
    by = {c.get("id"): c for c in story.get("characters") or [] if isinstance(c, dict)}
    return [by[i] for i in (chunk.get("cast") or []) if i in by]


CLOSE_UP = re.compile(r"\b(extreme )?close[- ]?up\b", re.I)


def allows_extras(chunk: dict, story: dict = None) -> bool:
    """Background figures are legitimate: a public setting, a crowd in the text, or a group character in the cast —
    but a setting word does not open a CLOSE-UP to bystanders (2026-11-12: "Close-up of Sage Dadhichi … illusions of
    a grand palace" let 'palace' allow extras, the model drew a crowd and the check counted Dadhichi 7 times)."""
    if chunk.get("crowd"):
        return True
    close = CLOSE_UP.search(str(chunk.get("image_prompt") or chunk.get("visual") or ""))
    if not close and EXTRAS.search(f"{chunk.get('visual', '')} {chunk.get('video_prompt', '')}"):
        return True
    return bool(story) and any(is_group(c) for c in cast_chars(story, chunk))


# "reclines on a silk couch … melancholic" is awake: only sleep words make a sleeper (2026-10-26, Yayati scene 33 was
# sent as "lying asleep" while the text described his frowning face)
POSES = (("lying asleep", r"sleep|asleep|slumber|rests peacefully|resting peacefully"),
         ("reclining", r"\blies\b|lying|reclin|rests (on|upon)|resting (on|upon)|lounging"), ("kneeling", r"kneel"), ("bowing", r"\bbow"),
         ("sitting", r"\bsits?\b|sitting|seated"))


def pose_of(c: dict, text: str, others: list = ()) -> str:
    """The pose the frame text gives this character when it is far from the standing reference portrait. With only
    "(once)" Qwen drew the standing reference AND a sleeping man — Muchukunda twice (bench 2026-10-24, 3 scenes)."""
    words = [w for w in re.findall(r"[\w-]+", str(c.get("name") or "").lower()) if w not in ("king", "lord", "queen", "sage")]
    low = str(text or "").lower()
    for w in words or [str(c.get("name") or "").lower()]:
        for m in re.finditer(rf"\b{re.escape(w)}\b", low):
            clause = re.split(r"[.;]", low[m.start():])[0][:90]
            # the clause ends where another character is named ("Kalayavana raises a foot over the sleeping King
            # Muchukunda" — the sleeping belongs to Muchukunda)
            other_words = [x for o in others for x in re.findall(r"[\w-]+", str(o).lower())
                           if x not in ("king", "lord", "queen", "sage") and x not in words]
            cut = min([clause.find(x, len(w)) for x in other_words if clause.find(x, len(w)) > 0] or [len(clause)])
            clause = clause[:cut]
            if cut < 90:  # drop the other character's own modifiers: "... over [the sleeping king] Muchukunda"
                art = re.search(r"\b(the|a|an|his|her)\b[\w ]{0,30}$", clause)
                clause = clause[:art.start()] if art else clause
            before = re.split(r"[.;,]", low[max(0, m.start() - 40):m.start()])[-1]
            for x in other_words:  # only modifiers directly in front of this name, not another character's verb
                if x in before:
                    before = before[before.rfind(x) + len(x):]
            before = (re.search(r"\b(the|a|an)\b[\w ]*$", before) or re.search(r"$", before)).group(0)
            for name, rx in POSES:
                if re.search(rx, clause) or re.search(rf"({rx})[\w ]{{0,25}}$", before):
                    return name
    return ""


def direction(story: dict, chunk: dict) -> str:
    """'Exactly 3 characters: Ganesha on the left — elephant head …; Parvati in the centre — …. No other people.'"""
    chars = cast_chars(story, chunk)
    if not chars:
        return NO_TEXT.strip() if allows_extras(chunk) else "No people or characters in this picture — the place only." + NO_TEXT
    # ONE placement per character: the storyboard's blocking when the director staged the shot. The default
    # left/centre/right used to be added on top of "Muchukunda foreground, bowing" — the model obeyed both and drew
    # him twice, standing left and bowing in front (all three stills variants, A/B 2026-10-22).
    # The shot text is the single source of placement: a shot with a "Staging:" clause gets no extra positions here
    # (the multi-shot split even keeps the parent's blocking — "standing" — under shot text that says "bowing").
    staged = "staging:" in str(chunk.get("video_prompt") or "").lower()
    pos = POSITIONS.get(len(chars)) or [f"position {k + 1} from the left" for k in range(len(chars))]
    # identity is short here: the per-character reference images carry the faces; long repeated descriptions buried
    # the action and the staging (2026-10-22)
    framed = bool(chunk.get("frame_text") and chunk.get("image_prompt"))
    names_all = [x.get("name") for x in chars]
    poses = [pose_of(c, chunk["image_prompt"], [n for n in names_all if n != c.get("name")]) if framed else ""
             for c in chars]
    parts = [f"{c.get('name')}{'' if staged or framed else ' ' + pos[k]}"
             f"{' — ' + poses[k] + ', the only ' + str(c.get('name')) + ' in the picture' if poses[k] else ' (once)'}"
             f" — {signature(c, 120)}" for k, c in enumerate(chars)]
    head = (f"Exactly {len(chars)} character{'s' if len(chars) > 1 else ''}: " if not allows_extras(chunk)
            else f"Main character{'s' if len(chars) > 1 else ''}: ")
    tail = "" if allows_extras(chunk) else " Nobody else in the picture."
    # frame text describes the moment and the staging itself; the generic geometry ("facing each other, overlapping")
    # on top of "walks into the cave" made Qwen draw both — the pair twice (bench 2026-10-24, scenes 23/24)
    geo = "" if chunk.get("frame_text") and chunk.get("image_prompt") else composition(story, chunk) + " "
    return geo + head + "; ".join(parts) + "." + tail + NO_TEXT


def composition(story: dict, chunk: dict) -> str:
    """Concrete, POSITIVE camera geometry for the shot (who faces whom, profile / three-quarter, who is nearer the
    camera). Negations ("not standing in a row, nobody poses for the camera") were ignored by the image model and
    two-character shots kept coming out as a line-up facing the viewer (owner review 2026-10-22)."""
    chars = cast_chars(story, chunk)
    names = [c.get("name") for c in chars]
    shot = str(chunk.get("shot") or "")
    if not names:
        return ""
    if len(names) == 1:
        a = names[0]
        if shot in ("close", "extreme_close"):
            return f"Composition: tight on {a}'s face in three-quarter view, eyes turned to the side, lit from one side."
        return (f"Composition: {a} seen in three-quarter view from the side, absorbed in the action, gaze directed "
                "at something inside the scene, body in motion.")
    a, b = names[0], names[1]
    if "staging:" in str(chunk.get("video_prompt") or "").lower():
        # positions and depth come from the shot's Staging alone (a second placement makes the model draw people
        # twice); add only orientation and gaze
        return (f"Composition: everyone seen from the side in profile or three-quarter view, bodies turned towards "
                f"each other and eyes on each other as staged, hands mid-gesture; the camera watches them, nobody "
                "looks into it.")
    rest = f" {', '.join(names[2:])} further back, turned towards them." if len(names) > 2 else ""
    if shot in ("over_shoulder",):
        return (f"Composition: over-the-shoulder view — the back of {a}'s head and shoulder large in the foreground "
                f"edge, {b} facing {a} in the middle distance, the two looking at each other.{rest}")
    if shot in ("close", "extreme_close"):
        return (f"Composition: close two-shot in profile — {a} and {b} face to face, noses pointing at each other, "
                f"{a} nearer the camera and partly out of focus, {b} sharp.{rest}")
    return (f"Composition: side view — {a} and {b} in profile or three-quarter view facing each other and looking "
            f"into each other's eyes, {a} nearer the camera and overlapping {b}, who stands further back; their "
            f"bodies turned towards each other, hands mid-gesture.{rest}")


# Without this every still came out as a full-length line-up posing at the camera (owner review 2026-10-22).
STAGING = {1: "Caught in the middle of the action, body turned three-quarters.",
           2: "They act with each other, facing and reacting to one another, mid-gesture, at different depths."}
NO_TEXT = " No text, letters, titles or watermarks anywhere in the picture."


def invariants(story: dict, chunk: dict) -> str:
    """Short identity locks for motion / edit prompts (things that must never change during the shot)."""
    chars = cast_chars(story, chunk)
    if not chars:
        return ""
    locks = []
    for c in chars:
        sig = signature(c, 160)
        arms = arms_of(c)
        locks.append(f"{c.get('name')} ({sig}{'; always exactly ' + str(arms) + ' arms' if arms else ''})")
    n = len(chars)
    return (f"Exactly {n} figure{'s' if n > 1 else ''} for the whole shot — nobody enters, leaves or is duplicated. "
            "Each keeps their head, skin colour, number of arms, costume and the SAME objects in the SAME hands: "
            + "; ".join(locks) + ".")


STATES = ("sleeping|slumbering|old|aged|elderly|ancient|kneeling|bowing|awakened|awakening|waking|weary|tired|exhausted|"
          "wise|blessed|grateful|startled|ageing|young|great|noble|warrior|sleepy|dying|wounded")
TITLES = ("king", "queen", "sage", "rishi", "prince", "princess", "demon", "goddess", "brahmin", "hunter", "minister")


def _epithets(story: dict) -> dict:
    """{character id: regex} for a title only one character carries ("King Muchukunda" → "the sleeping king"). The
    owner's Muchukunda shots said "Kalayavana kicks the sleeping king" / "the kneeling king": with only the named
    character in the cast the image model drew a stranger, and the extra-figure check then erased the real king
    (2026-10-23, scenes 28 and 39)."""
    holders = {}
    for c in story.get("characters") or []:
        for t in TITLES:
            if re.search(rf"\b{t}\b", str(c.get("name") or "").lower()):
                holders.setdefault(t, []).append(c.get("id"))
    # only state words may stand between "the" and the title — "the suspicious demon king" is someone else
    return {ids[0]: re.compile(rf"\bthe (?:(?:{STATES}) ){{0,2}}{t}\b") for t, ids in holders.items() if len(ids) == 1}


def mentioned(story: dict, text: str) -> list:
    """Story characters named in a prompt (name, id, alias, or a title only they carry: "the old king")."""
    out = []
    low = (text or "").lower()
    epi = _epithets(story)
    for c in story.get("characters") or []:
        names = {str(c.get("name") or ""), str(c.get("id") or "").replace("_", " ")} | set(c.get("aliases") or [])
        if any(n and re.search(rf"\b{re.escape(n.lower())}\b", low) for n in names) \
                or (c.get("id") in epi and epi[c.get("id")].search(low)):
            out.append(c.get("id"))
    return out


def reconcile_cast(story: dict, chunks: list) -> list:
    """Each shot's cast = the characters its own text names (possessives like "Krishna's chakra" name an object, not a
    figure). The storyboard and the multi-shot split rewrite the text after the script's own reconciliation, which left
    "Muchukunda bowing before Krishna" with cast [muchukunda]: the image model drew a second figure and, having only
    Muchukunda's reference, gave it his face (3 of 24 shots, 2026-10-22). Returns the indexes it changed."""
    changed = []
    for i, ch in enumerate(chunks or []):
        if not isinstance(ch, dict):
            continue
        raw = f"{ch.get('video_prompt', '')} {ch.get('visual', '')}"
        text = re.sub(r"\b[\w-]+['’]s\b", " ", raw)
        named = [x for x in mentioned(story, text) if x]
        if not named:
            continue
        # a member shown only in part ("Kalayavana's foot") or as an unnamed figure ("a dark warrior's silhouette")
        # stays: dropping him left a reference-less figure that the extra-figure check then erased
        part = set(mentioned(story, " ".join(re.findall(r"\b([\w-]+)['’]s\b", raw))))
        unnamed = re.search(r"\b(silhouette|figure|shadow|stranger|warrior|someone)\b", text.lower())
        named += [x for x in ch.get("cast") or [] if x not in named and (x in part or unnamed)]
        named = list(dict.fromkeys(named))[:4]  # one id once (a duplicate held Virasena before drawing, 2026-11-12)
        if named and named != list(ch.get("cast") or []) and (set(named) != set(ch.get("cast") or [])
                                                              or len(ch.get("cast") or []) != len(named)):
            ch["cast"] = named
            changed.append(i)
    return changed
