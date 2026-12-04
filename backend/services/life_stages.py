"""Life stages: a character drawn at every age the story shows, keeping who they are and changing what they wear
(owner 2026-10-26: "modify character's portrait with increasing age and maturity without mixing up identities — most
stories involve long time periods"; "different timeline should also have different dressing, at least different colours").

1. Timeline (plan): walk the scenes in order and track each character's age — explicit cues ("old Yayati", "the boy
   Dhruva", "middle-aged Kardama", "young again") and time jumps ("twelve years later", "कई वर्ष बाद") that age everyone.
   A stage holds until the next cue. Stages: child <13, youth 13-24, adult 25-44, middle 45-59, old 60+.
2. Variant: each (character, stage) the story needs beyond the base portrait becomes its own character `<id>_<stage>`
   (saved to the library like any other), with its own age and a costume in colours no other cast member wears in
   that story (or what the scene text says: "simple saffron robes" for a king who renounced).
3. Drawing: an instruction edit of the NEAREST stage already drawn (a chain youth → adult → middle → old keeps the face
   better than one jump — measured by calibrate()), never a fresh text portrait.
4. Identity gate, calibrated (db.settings "age_calibration"): ArcFace similarity to the character's own neighbouring
   stage must reach own_min[gap] AND beat every other character's portrait in the cast by `margin`; up to 3 takes with
   stronger identity wording, the best kept and flagged when none passes. Measured 2026-10-26 before this existed: Old
   Yayati was closer to Old Puru (0.64) and Sage Shukracharya (0.55) than to young Yayati (0.31).
"""
import hashlib
import re

from db import db

STAGES = ["child", "youth", "adult", "middle", "old"]
STAGE_AGE = {"child": 8, "youth": 19, "adult": 35, "middle": 52, "old": 72}
WORD_NUM = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
            "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "many": 15,
            "several": 8, "some": 5, "few": 3, "कई": 15, "अनेक": 15, "बारह": 12, "दस": 10, "बीस": 20}
DEFAULT_CAL = {"own_min": {"1": 0.35, "2": 0.22, "3": 0.15, "4": 0.12}, "margin": 0.0, "method": "chain",
               "calibrated": False}
COLOURS = ("red", "crimson", "scarlet", "maroon", "saffron", "orange", "yellow", "gold", "golden", "mustard", "green",
           "emerald", "olive", "teal", "blue", "indigo", "navy", "sapphire", "purple", "violet", "plum", "pink", "rose",
           "white", "ivory", "cream", "black", "grey", "gray", "silver", "brown", "copper", "bronze", "ochre", "beige")
GARMENT = re.compile(r"\b(silk|sari|saree|dhoti|robe|robes|attire|garment|garments|cloth|dress|kurta|angavastram|"
                     r"uttariya|shawl|tunic|armour|armor|lehenga|blouse|drape|drapes|costume)\b", re.I)
PALETTES = ["deep maroon and gold", "teal and silver", "ivory and gold", "indigo and copper", "mustard yellow and brown",
            "olive green and cream", "plum and silver", "sky blue and white", "rust orange and bronze", "black and gold"]
# clothing only — "forest hermitage" or "tapasya" say where / what, not what he wears
ASCETIC = re.compile(r"\b(?:(?:simple |plain )?(?:saffron|ochre|ascetic|bark|deerskin|deer-skin|hermit's) (?:robes?|garments?|"
                     r"clothes|cloth|dhoti|attire)|dressed as an? (?:ascetic|sannyasi|hermit|renunciant)|bark cloth)\b", re.I)


def implied_age(c: dict) -> int:
    """A description without a number still says roughly how old ("a young bride", "an aged sage", "newborn")."""
    d = f"{c.get('name')} {c.get('description')}".lower()
    if re.search(r"\b(newborn|infant|baby|toddler)\b", d):
        return 1
    if re.search(r"\b(child|boy|girl|little)\b", d):
        return 8
    if re.search(r"\b(old|aged|elderly|white beard|white-bearded|grey beard|ancient)\b", d):
        return 70
    if re.search(r"\b(young|youthful|maiden|bride|teen\w*|prince|princess)\b", d):
        return 20
    return 32


def stage_of(age) -> str:
    if age is None:
        return ""
    return "child" if age < 13 else "youth" if age < 25 else "adult" if age < 45 else "middle" if age < 60 else "old"


def _mask_others(c: dict, text: str, cast: list) -> str:
    """Hide other characters whose names contain this one's ("Baby Kapila" is not Lord Kapila as a baby) and
    relationship phrases ("her child Kapila" is her son, not a child)."""
    t = text.lower()
    for o in cast or []:
        if o.get("id") != c.get("id") and o.get("age_of") != c.get("id"):
            for nm in {str(o.get("name") or ""), *(o.get("aliases") or [])}:
                if len(nm) > 3:
                    t = re.sub(rf"\b{re.escape(nm.lower())}\b", " someone ", t)
    return re.sub(r"\b(?:her|his|their|my|your|our|own|divine|beloved|only)\s+(?:baby|infant|child|little|boy|girl|son|daughter)\b",
                  " kin ", t)


def _cues(c: dict, text: str, cast: list = None) -> str:
    """The stage a scene's text explicitly puts character c in ('' = no cue; 'base' = back to their base age)."""
    from services.cast_design import OLD_ADJ, TITLE, _names
    n, t = _names(c), _mask_others(c, text, cast)
    if not n:
        return ""
    who = rf"(?:{TITLE})?(?:{n})\b"
    if re.search(rf"\b(?:{n})\b[^.;]{{0,60}}\b(?:young again|youth (?:is )?restored|regain\w*\s+(?:his|her)\s+youth|"
                 rf"becom\w* young|young and radiant)\b", t):
        return "base"
    if re.search(rf"\b(?:baby|infant|newborn|child|little|boy|girl|toddler|small)\s+{who}", t) or \
            re.search(rf"\b(?:{n})\b[^.;]{{0,40}}\bas an? (?:small |little |young )?(?:child|boy|girl|infant)\b", t):
        return "child"
    if re.search(rf"\b{OLD_ADJ}\s+{who}", t) or re.search(rf"\bthe\s+{OLD_ADJ}\s+(?:{n})\b", t) or \
            re.search(rf"\b(?:{n})\b[^.;]{{0,50}}\b(?:as|into|now)\s+(?:a|an)\s+(?:\w+\s+){{0,2}}old\s+(?:man|woman)\b", t):
        return "old"
    if re.search(rf"\b(?:middle-aged|greying|graying|grey-haired|gray-haired|mature|older)\s+{who}", t):
        return "middle"
    if re.search(rf"\b(?:grown[- ]up|full[- ]grown|fully[- ]grown|grown|adult)\s+{who}", t) or \
            re.search(rf"\b(?:{n})\b[^.;]{{0,30}}\b(?:now grown|all grown|grown up|grows up|grew up|now an adult|"
                      rf"now a man|now a woman|as an adult)\b", t):
        return "adult"
    if re.search(rf"\b(?:teenage|adolescent)\s+{who}", t):
        return "teen"
    if re.search(rf"\b(?:young|youthful)\s+{who}", t):
        return "youth"
    return ""


# what nobody does in swaddling clothes: wage war, be crowned, sit on a throne by themselves
DEED = re.compile(r"battlefield|\bleads? (?:his|her|the|an?) army|drawn bow|ready for war|going to war|\bbeing crowned|"
                  r"\bis crowned|\bcrowned as|crown (?:up)?on (?:his|her) head|"
                  r"\b(?:seated|sitting|sits) (?:up)?on (?:a|an|the|his|her) (?:\w+ )?throne")
INFANT = re.compile(r"\b(?:baby|infant|newborn|cradle|lap|carried|held in|in (?:his|her) arms)\b")


def _reigns(c: dict, text: str) -> bool:
    from services.cast_design import _names
    n = _names(c)
    return bool(n and re.search(rf"\b(?:{n})\b[^.;]{{0,20}}\b(?:ruling|rules|reigns|reigning)\b", text.lower()))


def _outgrown(c: dict, text: str, cast: list = None) -> bool:
    """An infant whom the scene gives an adult's deed has grown up, also when the script doesn't say so (2026-11-22:
    Mandhata was crowned and went to war as a swaddled baby)."""
    from services.cast_design import _names
    n, t = _names(c), _mask_others(c, text, cast)
    if not n or INFANT.search(t):
        return False
    m = re.search(rf"\b(?:{n})\b[^.;]{{0,90}}", t)
    return bool(m and DEED.search(m.group(0)))


def _jump(text: str) -> int:
    """Years a scene's text moves the story forward ("twelve years later", "years passed", "कई वर्ष बाद")."""
    t = text.lower()
    m = re.search(r"\b(\d{1,3}|" + "|".join(k for k in WORD_NUM if k.isascii()) + r")\s+(?:long\s+)?years?\s+"
                  r"(?:later|passed|have passed|had passed|went by|go by|pass)\b", t)
    if m:
        v = m.group(1)
        return int(v) if v.isdigit() else WORD_NUM.get(v, 0)
    if re.search(r"\b(?:decades|many years|years) (?:later|passed|went by)\b", t):
        return 20 if "decades" in t else 15
    m = re.search(r"(\d{1,3}|कई|अनेक|बारह|दस|बीस)\s*(?:वर्ष|वर्षों|साल|सालों)\s*(?:बाद|बीत|गुज़र|गुजर)", text)
    if m:
        v = m.group(1)
        return int(v) if v.isdigit() else WORD_NUM.get(v, 0)
    return 0


def plan(story: dict, chunks: list) -> dict:
    """{base id: {scene index: stage}} for scenes where a human character with a known age appears at a stage other
    than their base portrait's. Explicit cues win; time jumps age everyone; an aging-in-progress scene keeps the base."""
    from services.cast_design import _human, age
    out = {}
    for c in story.get("characters") or []:
        if not isinstance(c, dict) or not _human(c) or c.get("age_of"):
            continue
        base_age = age(c) if age(c) is not None else implied_age(c)
        base_stage, cur, forced, attire = stage_of(base_age), base_age, "", ""
        scenes = {}
        for i, ch in enumerate(chunks):
            vis = f"{ch.get('visual') or ''} {ch.get('video_prompt') or ''}"
            cur += _jump(f"{vis} {ch.get('voiceover') or ''}")
            cue = _cues(c, vis, story.get("characters"))
            if not cue and base_age <= 2 and _outgrown(c, vis, story.get("characters")):
                cue = "adult"
            if cue == "adult" and base_stage != "child":
                cue = ""          # "grown-up" only matters for someone drawn as a child
            if base_stage == "child" and cue in ("", "youth") and _reigns(c, vis):
                cue = "adult"     # "King Dhruva ruling justly": the child hero has grown up
            if cue == "youth" and base_stage == "child" and base_age > 2:
                cue = "base"      # "Young Dhruva" is the five-year-old himself, not a youth of 19
            if cue == "teen":
                cue = "youth"
            if cue == "youth" and base_stage in ("youth", "adult"):
                cue = "base"  # "young Yayati" in a myth means not-yet-old: his own portrait, not a teenager
            if cue == "base":
                forced, cur, attire = "", base_age, ""
            elif cue:
                forced = cue
            if _attire_cue(c, vis, story.get("characters")):
                attire = "ascetic"  # renounced: a period of its own, with its own clothes, until he is young again
            st = forced or stage_of(cur)
            ids = set(ch.get("cast") or [])
            here = c["id"] in ids or any(x.startswith(f"{c['id']}_") for x in ids)
            if here and (st != base_stage or attire):
                scenes[i] = st + (f"_{attire}" if attire else "")
        if scenes:
            out[c["id"]] = scenes
    return out


def _attire_cue(c: dict, text: str, cast: list = None) -> bool:
    """The scene dresses this character as a renunciant ("Yayati, dressed in simple saffron robes, walking …")."""
    from services.cast_design import _names
    n, t = _names(c), _mask_others(c, text, cast)
    m = re.search(rf"\b(?:{n})\b[^.;]{{0,80}}", t) if n else None
    return bool(m and ASCETIC.search(m.group(0)))


def _colours_in(text: str) -> set:
    return {w for w in COLOURS if re.search(rf"\b{w}\b", text.lower())}


def costume(c: dict, stage: str, cast: list, scene_texts: list, k: int) -> str:
    """The stage's costume: what the scene text says (an ascetic's saffron robes), else a palette whose colours no
    other cast member (or this character's other stages) wears."""
    from services.cast_design import gender
    g = gender(c)
    if stage.endswith("_ascetic"):
        return "simple saffron ascetic robes, rudraksha beads, no crown and no jewellery"
    stage = stage.split("_")[0]
    used = _colours_in(str(c.get("description") or ""))  # never this character's own colours either
    for o in cast:
        used |= _colours_in(str(o.get("description") or ""))
    overlap = {p: len(_colours_in(p) & used) for p in PALETTES}
    free = [p for p in PALETTES if overlap[p] == min(overlap.values())]  # least shared colours (often none)
    pal = free[(int(hashlib.sha256(f"{c['id']}:{stage}".encode()).hexdigest()[:6], 16) + k) % len(free)]
    royal = re.search(r"\b(king|queen|prince|princess|emperor|raja|rani)\b", f"{c.get('name')} {c.get('description')}", re.I)
    if stage == "child":
        garment = "simple cotton frock" if g == "f" else "simple cotton dhoti and a small upper cloth"
    else:
        garment = ("silk sari" if g == "f" else "silk dhoti and angavastram") + (" with royal jewellery" if royal else "")
    return f"{pal} {garment}"


def _strip_costume(desc: str) -> str:
    """The description without its costume clauses (colours / garments / crown) — the stage costume replaces them."""
    parts = [p.strip() for p in re.split(r"[,;]", desc) if p.strip()]
    keep = [p for p in parts if not (GARMENT.search(p) or _colours_in(p) and not re.search(rf"\b(?:skin|eyes?|{HAIRY[3:-1]})\b", p, re.I)
                                     or re.search(r"\b(crown|tiara|armband|bracelet|necklace|pendant)\b", p, re.I))]
    return ", ".join(keep)


HAIRY = r"(?:hair|beard|moustache|mustache|eyebrows|brows|stubble|goatee|sideburns|locks|braid|bun|knot|plait)"
DARK = r"(?:jet[- ]black|raven[- ]black|black|dark brown|dark|brown|ebony)"
LIGHT = r"(?:white|silver|grey|gray|snow[- ]white|salt-and-pepper)"
TONE = {"old": "white", "middle": "grey-streaked", "child": "black", "youth": "black", "adult": "black"}


def recolour_hair(desc: str, stage: str) -> str:
    """Every hair colour in a stage description follows the stage — head hair, beard, moustache AND eyebrows (2026-10-26:
    Old Yayati kept "a thick black moustache and a short trimmed black beard" next to "a long white beard", and the
    stills drew a white-haired king with a black beard)."""
    stage = stage.split("_")[0]
    want = TONE.get(stage)
    if not want:
        return desc
    src = DARK if stage in ("old", "middle") else LIGHT
    # "<colour> [up to 3 words] <hair word>" — e.g. "thick black upturned moustache", "long wavy black hair"
    return re.sub(rf"(?<!no )(?<!without )\b{src}\b(?=(?:[\s-]+[\w-]+){{0,3}}?\s+{HAIRY}\b)", want, desc, flags=re.I)


def contradictions(desc: str, stage: str) -> list:
    """Hair colours in a stage description that contradict the stage (must be empty before anything is drawn)."""
    stage = stage.split("_")[0]
    bad = DARK if stage == "old" else LIGHT if stage in ("child", "youth", "adult") else None
    if not bad:
        return []
    return [m.group(0) for m in re.finditer(rf"\b{bad}\b(?:[\s-]+[\w-]+){{0,3}}?\s+{HAIRY}\b", desc, re.I)
            if not re.search(r"\b(?:no|without|never|not)\s+$", desc[:m.start()], re.I)]  # "no dark hair anywhere"


LOOK = {
    ("m", "child"): "a small boy of about 8 with a round child's face and short child proportions",
    ("f", "child"): "a small girl of about 8 with a round child's face and short child proportions",
    ("m", "youth"): "a youth of about 19, smooth young face",
    ("f", "youth"): "a young woman of about 19, smooth young face",
    ("m", "adult"): "a man of about 35",
    ("f", "adult"): "a woman of about 35",
    ("m", "middle"): "a man of about 52: grey streaks at the temples and in the beard, fine lines around the eyes, fuller face",
    ("f", "middle"): "a woman of about 52: grey streaks in the hair, fine lines around the eyes, fuller face",
    ("m", "old"): "an old man of about 72: white hair, white beard, white moustache and white eyebrows — no dark hair "
                  "anywhere — deep wrinkles, thinner face, slightly stooped",
    ("f", "old"): "an old woman of about 72: white hair in a bun with no dark strands, white eyebrows, deep wrinkles, "
                  "thinner face, slightly stooped",
}


def variant(c: dict, stage: str, cast: list, scene_texts: list, k: int = 0) -> dict:
    from services.cast_design import TITLE, gender
    g = gender(c) or "m"
    period = stage
    stage, _, attire = stage.partition("_")
    name = str(c.get("name") or c["id"])
    short = re.sub(rf"^{TITLE}", "", name, flags=re.I)
    label = {"child": "Child", "youth": "Young", "middle": "Middle-aged", "old": "Old", "adult": ""}[stage] \
        + (" Ascetic" if attire == "ascetic" else "")
    label = label.strip() or "Ascetic"
    body = _strip_costume(re.sub(r"\b\d{1,3}\s*(?:years?|yrs?)[\s-]*old\b", f"about {STAGE_AGE[stage]} years old",
                                 str(c.get("description") or ""), flags=re.I))
    if stage in ("middle", "old"):
        body = re.sub(r",?\s*clean[- ]shaven[^,.]*", "", body, flags=re.I)
    body = recolour_hair(body, stage)
    bad = contradictions(body, stage)
    if bad:
        raise ValueError(f"{c.get('id')} {period}: hair colour contradicts the stage: {bad}")
    dress = costume(c, period, cast, scene_texts, k)
    vid = f"{c['id']}_{period}"
    return {"id": vid, "name": f"{label} {name}", "stage": period, "age_of": c["id"], "costume": dress,
            "aliases": [f"{label.lower()} {short}", f"{label.lower()} {name}".lower()]
                       + ([f"aged {short}", f"elderly {short}"] if stage == "old" else [])
                       + ([f"little {short}", f"child {short}", f"boy {short}" if g == "m" else f"girl {short}"]
                          if stage == "child" else []),
            "description": f"{body.rstrip('. ')}; now {LOOK[(g, stage)]}; wearing {dress}; the same face, eyes and nose "
                           f"as {short} at every age."}


def edit_instruction(v: dict, base: dict, take: int) -> str:
    from services.cast_design import gender
    who = "man" if gender(base) == "m" else "woman"
    lock = ["Keep the exact same face shape, eyes, eyebrows, nose, mouth and skin tone so it is unmistakably the same "
            "person.",
            "This is the SAME person — change only the signs of age; the face shape, eyes, nose and mouth must stay "
            "identical to the reference.",
            "Identity is the priority: keep the same eyes, nose, mouth and jawline exactly, add age only through hair "
            "colour, skin texture and lines; keep the beard short enough to show the jaw."][min(take, 2)]
    return (f"Show this exact same {who} as {v['description'].split('; now ', 1)[-1].split('; the same face')[0]}. "
            f"{lock} Same pose, framing and plain background. One figure only, no text.")


async def calibration() -> dict:
    d = await db.settings.find_one({"_id": "age_calibration"}) or {}
    return {**DEFAULT_CAL, **{k: v for k, v in d.items() if k != "_id"}}


def gap(a: str, b: str) -> int:
    return abs(STAGES.index(a.split("_")[0]) - STAGES.index(b.split("_")[0]))


def judge(own: float, others: list, g: int, cal: dict) -> dict:
    """The calibrated identity verdict for one stage portrait."""
    worst = max([o for o in others if o is not None] or [0.0])
    need = float(cal["own_min"].get(str(min(max(g, 1), 4)), 0.12))
    ok = own is not None and own >= need and own - worst >= float(cal["margin"])
    return {"ok": bool(ok), "own": own, "closest_other": round(worst, 3), "own_min": need,
            "margin": None if own is None else round(own - worst, 3)}


async def calibrate(style: str = "painterly_cinematic", note=None) -> dict:
    """Measure, don't guess: age 6 distinct set faces (3 women, 3 men) through the stages twice — chained (one stage per
    edit) and direct (one jump) — then compare GENUINE similarity (a person vs their own earlier stage) with IMPOSTOR
    similarity (two different people at the same stage, e.g. two white-bearded old men). Stores in db.settings
    "age_calibration": own_min per stage gap (10th percentile of genuine), margin 0, and the method whose aged faces
    most often stay closer to their own past self than to anyone else."""
    import asyncio
    import statistics
    from pathlib import Path
    from services import face_id, studio_repair
    faces = [f async for f in db.face_refs.find({"style": style, "band": "young"})]
    ids = [f for f in faces if f["gender"] == "f"][:3] + [f for f in faces if f["gender"] == "m"][:3]
    if len(ids) < 4:
        return {"error": "face set too small"}
    if note:
        await note(f"Age calibration on {len(ids)} identities (chained and direct)")
    stages = ["youth", "adult", "middle", "old"]

    async def edit(src, f, st, how):
        base = {"id": f["_id"], "description": f"{'Female' if f['gender'] == 'f' else 'Male'}, 19 years old"}
        v = variant(base, st, [], [])
        return Path(await studio_repair.edit("calibration", 950, Path(src), edit_instruction(v, base, 0),
                                             int(hashlib.sha256(f"cal:{f['_id']}:{st}:{how}".encode()).hexdigest()[:8], 16)))

    async def chain(f):
        out, src = {"youth": Path(f["path"])}, f["path"]
        for st in stages[1:]:
            src = await edit(src, f, st, "chain")
            out[st] = src
        return out

    async def direct(f):
        return {"youth": Path(f["path"]), **{st: await edit(f["path"], f, st, "direct") for st in ("middle", "old")}}

    runs = {"chain": await asyncio.gather(*[chain(f) for f in ids], return_exceptions=True),
            "direct": await asyncio.gather(*[direct(f) for f in ids], return_exceptions=True)}
    stats = {}
    for how, res in runs.items():
        ok = [r for r in res if isinstance(r, dict)]
        genuine, impostor, wins, total = {}, {}, 0, 0
        for a, ra in enumerate(ok):
            for st in ("middle", "old"):
                if st not in ra:
                    continue
                g = gap("youth", st)
                own = await asyncio.to_thread(face_id.similarity, ra[st], ra["youth"])
                oth = [await asyncio.to_thread(face_id.similarity, ra[st], rb[st]) for b, rb in enumerate(ok)
                       if b != a and st in rb]
                if own is not None:
                    genuine.setdefault(str(g), []).append(own)
                    impostor.setdefault(st, []).extend(o for o in oth if o is not None)
                    total += 1
                    wins += own > max([o for o in oth if o is not None] or [0])
        stats[how] = {"genuine": genuine, "impostor": impostor, "own_beats_all_others": f"{wins}/{total}",
                      "win_rate": wins / total if total else 0}
    best = max(stats, key=lambda h: stats[h]["win_rate"])
    q10 = lambda xs: sorted(xs)[max(0, int(len(xs) * 0.1) - 0)] if xs else None
    own_min = dict(DEFAULT_CAL["own_min"])
    for g, xs in stats[best]["genuine"].items():
        own_min[g] = round(max(0.08, q10(xs) - 0.02), 3)
    if best == "chain":  # a chain step is one stage: its own floor is the 1-gap genuine level, measured directly too
        steps = []
        for r in runs["chain"]:
            if isinstance(r, dict):
                for x, y in zip(stages, stages[1:]):
                    if x in r and y in r:
                        s = await asyncio.to_thread(face_id.similarity, r[y], r[x])
                        if s is not None:
                            steps.append(s)
        if steps:
            own_min["1"] = round(max(0.15, q10(steps) - 0.02), 3)
            stats["chain"]["one_step"] = {"median": round(statistics.median(steps), 3), "n": len(steps)}
    cal = {"own_min": own_min, "margin": 0.0, "method": best, "calibrated": True, "stats": stats,
           "at": __import__("models").utcnow()}
    await db.settings.replace_one({"_id": "age_calibration"}, {"_id": "age_calibration", **cal}, upsert=True)
    print(f"[faces] age calibration: method={best} own_min={own_min} "
          f"{ {h: stats[h]['own_beats_all_others'] for h in stats} }", flush=True)
    return {k: v for k, v in cal.items() if k != "stats"} | {"win": {h: stats[h]["own_beats_all_others"] for h in stats}}
