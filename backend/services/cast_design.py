"""Independent characters (owner 2026-10-26: "insist creating more independent characters in the asset library — in
Yayati, Yayati and Puru look almost the same").

Two causes, measured on Yayati's cast:
  * The portrait prompt carried age, skin, hair and costume but nothing about the face, so the image model drew its one
    default handsome face for every young man (Yayati~Puru ArcFace 0.63, Devayani~Sharmishta 0.62; distinct characters
    median 0.18). face_traits() gives every new human portrait a concrete face — shape, nose, brows, eyes, build, facial
    hair — chosen so no two characters of the same gender in a cast share them.
  * A story where a character's age changes (Yayati cursed old, Puru giving his youth) had one young portrait per
    character, and the image model follows the portrait over the text: 14 "old Yayati" scenes were drawn young.
    age_variants() makes the older self its own character ("Old King Yayati", saved to the library like any other)
    drawn by editing the base portrait (same face, aged), and points every scene where that character is old at it.
"""
import hashlib
import re

POOLS = {
    "m": {"face": ["long oval face with high cheekbones", "square face with a strong jaw", "round soft face with full cheeks",
                   "lean angular face with hollow cheeks", "long narrow face with a prominent chin"],
          "nose": ["long straight nose", "short rounded nose", "prominent hooked aquiline nose", "broad nose",
                   "sharp narrow nose"],
          "brows": ["thick straight heavy eyebrows", "thin arched eyebrows", "bushy low eyebrows", "softly curved eyebrows"],
          "eyes": ["deep-set narrow eyes", "large wide-set eyes", "hooded heavy-lidded eyes", "almond eyes set close together"],
          "facial_hair": ["thick upturned moustache", "short neat beard", "clean-shaven", "thin moustache"]},
    "f": {"face": ["oval face with high cheekbones", "round soft face with dimpled cheeks", "heart-shaped face with a pointed chin",
                   "long narrow face with a defined jaw", "wide face with strong cheekbones"],
          "nose": ["small upturned nose", "long straight elegant nose", "softly rounded nose", "sharp narrow nose"],
          "brows": ["thin high-arched eyebrows", "thick natural straight eyebrows", "softly curved eyebrows",
                    "sharply angled eyebrows"],
          "eyes": ["large doe eyes", "narrow almond eyes", "hooded heavy-lidded eyes", "wide-set round eyes"],
          "lips": ["thin lips", "full lips", "wide expressive mouth"]},
}
BUILDS = {"m": {"young": ["slim boyish build", "lean wiry build", "athletic build"],
                "adult": ["broad-shouldered heavy build", "lean wiry build", "tall muscular build", "stocky build"],
                "old": ["thin frail build", "stout heavy build", "tall bony build"]},
          "f": {"young": ["slender build", "petite build", "athletic build"],
                "adult": ["slender willowy build", "full-figured build", "petite build", "tall athletic build"],
                "old": ["thin frail build", "plump build", "small stooped build"]}}
HAIR_WORDS = re.compile(r"beard|moustache|mustache|clean-shaven|clean shaven|stubble", re.I)
BUILD_WORDS = re.compile(r"\b(build|muscular|slender|stout|heavyset|thin|lean|plump|petite|frail)\b", re.I)


def gender(c: dict) -> str:
    d = f" {c.get('description') or ''} ".lower()
    if re.search(r"\b(female|woman|girl|queen|princess|goddess|mother|daughter)\b", d):
        return "f"
    if re.search(r"\b(male|man|boy|king|prince|sage|god|father|son)\b", d):
        return "m"
    return ""


def age(c: dict):
    m = re.search(r"(\d{1,3})[\s-]*(?:years?|yrs?)[\s-]*old", str(c.get("description") or ""), re.I)  # also "5-year-old"
    return int(m.group(1)) if m else None


GROUP_WORDS = re.compile(r"\b(soldiers|army|armies|troops|warriors|crowd|crowds|courtiers|villagers|citizens|people|"
                         r"devotees|attendants|guards|maidens|ministers|priests|demons|asuras|devas|monkeys|vanaras|"
                         r"followers|disciples|townsfolk|onlookers|spectators|audience|horde)\b", re.I)


def is_group(c: dict) -> bool:
    """A group character ("Manipura soldiers", "Hastinapura court crowd", "Royal army soldiers"): many people drawn from
    one entry. Scripts rarely set c["group"], so the name decides too."""
    return bool(c.get("group")) or bool(GROUP_WORDS.search(str(c.get("name") or "")))


def _human(c: dict) -> bool:
    return bool(gender(c)) and not c.get("group") and not re.search(r"\b(animal|bird|serpent|elephant|horse|cow|deer)\b",
                                                                      str(c.get("description") or ""), re.I)


def face_traits(chars: list, existing: dict = None) -> dict:
    """{character id: "Face: …" sentence} for each human character in `chars`, each trait chosen to differ from every
    same-gender character already given one (existing: {id: {trait: value}} for characters drawn earlier)."""
    taken = {k: dict(v) for k, v in (existing or {}).items()}
    out = {}
    for c in chars:
        if not _human(c):
            continue
        g, desc = gender(c), str(c.get("description") or "")
        a = age(c)
        pools = dict(POOLS[g], build=BUILDS[g]["young" if a and a < 25 else "old" if a and a >= 55 else "adult"])
        if HAIR_WORDS.search(desc):
            pools.pop("facial_hair", None)  # the script already says beard / clean-shaven
        if BUILD_WORDS.search(desc):
            pools.pop("build", None)
        peers = [t for k, t in taken.items() if t.get("_g") == g]
        mine = {"_g": g}
        seed = int(hashlib.sha256(str(c.get("id")).encode()).hexdigest()[:8], 16)
        for n, (trait, opts) in enumerate(pools.items()):
            start = (seed >> (3 * n)) % len(opts)
            order = opts[start:] + opts[:start]
            used = [p.get(trait) for p in peers]
            mine[trait] = min(order, key=lambda o: used.count(o))  # first option nobody of this gender has yet
        taken[c["id"]] = mine
        c["face_traits"] = mine  # kept on the character: a later contrast re-render avoids these
        out[c["id"]] = "Face: " + ", ".join(v for k, v in mine.items() if k != "_g") + "."
    return out


# ---------------- age variants ----------------
OLD_ADJ = r"(?:old|aged|elderly|ageing|aging|withered|white-haired|frail)"
TITLE = r"(?:king|queen|sage|prince|princess|rishi|lord)\s+"


def _names(c: dict) -> str:
    bits = {str(c.get("name") or ""), str(c.get("id") or "").replace("_", " ")} | set(c.get("aliases") or [])
    bits |= {re.sub(rf"^{TITLE}", "", b, flags=re.I) for b in list(bits)}
    return "|".join(re.escape(b.lower()) for b in sorted(bits, key=len, reverse=True) if len(b) > 2)


def _cues(c: dict, text: str):
    """(old, young) cue for character c in one scene's English visual text."""
    n, t = _names(c), text.lower()
    if not n:
        return False, False
    old = re.search(rf"\b{OLD_ADJ}\s+(?:{TITLE})?(?:{n})\b", t) or \
        re.search(rf"\b(?:{n})\b[^.;]{{0,50}}\b(?:as|into|now)\s+(?:a|an)\s+(?:\w+\s+){{0,2}}old\s+(?:man|woman)\b", t) or \
        re.search(rf"\bthe\s+{OLD_ADJ}\s+(?:{n})\b", t)
    young = re.search(rf"\b(?:{n})\b[^.;]{{0,60}}\b(?:young again|youth (?:is )?restored|regain\w*\s+(?:his|her)\s+youth|"
                      rf"becom\w* young|young and radiant)\b", t)
    return bool(old), bool(young)


def plan_age_states(story: dict, chunks: list) -> dict:
    """{base id: [scene indexes where they are old]} for young characters (< 50) the script shows old in 2+ scenes.
    An explicit cue ("Old Yayati", "Puru now appearing as a frail old man") makes the character old from that scene on,
    until a "young again" cue; an aging-in-progress scene ("rapidly aging") keeps the young portrait."""
    plan = {}
    for c in story.get("characters") or []:
        if not isinstance(c, dict) or not _human(c) or c.get("age_of") or (age(c) or 99) >= 50:
            continue
        old, scenes = False, []
        for i, ch in enumerate(chunks):
            text = f"{ch.get('visual') or ''} {ch.get('video_prompt') or ''}"
            o, y = _cues(c, text)
            if y:
                old = False
            elif o:
                old = True
            if old and {c.get("id"), f"{c.get('id')}_old"} & set(ch.get("cast") or []):
                scenes.append(i)
        if len(scenes) >= 2:
            plan[c["id"]] = scenes
    return plan


def old_variant(c: dict) -> dict:
    g, a = gender(c), age(c)
    desc = re.sub(r"\b\d{1,3}\s*(?:years?|yrs?)[\s-]*old\b", "about 75 years old", str(c.get("description") or ""), flags=re.I)
    desc = re.sub(r",?\s*clean[- ]shaven[^,.]*", "", desc, flags=re.I)
    from services.life_stages import recolour_hair
    desc = recolour_hair(desc, "old")  # beard, moustache and eyebrows too, not only the head hair
    look = ("now an old man: long white hair and a long white beard, deep wrinkles, sunken cheeks, thin stooped body"
            if g == "m" else "now an old woman: white hair in a loose bun, deep wrinkles, sunken cheeks, thin stooped body")
    name = str(c.get("name") or c["id"])
    short = re.sub(rf"^{TITLE}", "", name, flags=re.I)
    return {"id": f"{c['id']}_old", "name": f"Old {name}", "aliases": [f"old {short}", f"aged {short}", f"elderly {short}",
                                                                        f"old {name}".lower()],
            "description": f"{desc.rstrip('. ')}; {look}; the same face, eyes and nose as the young {short}.",
            "age_of": c["id"], "base_age": a}


def apply_states(story: dict, chunks: list) -> list:
    """Point each scene's cast at the older self wherever story.age_states says so (also after a cast reconciliation,
    which matches the base name inside "Old Yayati"). Returns changed indexes."""
    states = story.get("age_states") or {}
    changed = []
    for vid, scenes in states.items():
        # an older self (age_of) or another form of the same being (form_of: Indra disguised as a Brahmin)
        base = next((c.get("age_of") or c.get("form_of") for c in story.get("characters") or [] if c.get("id") == vid), None)
        if not base:
            continue
        for i in scenes:
            if i >= len(chunks) or not isinstance(chunks[i], dict):
                continue
            cast = list(chunks[i].get("cast") or [])
            new = [vid if x == base else x for x in cast]
            if base not in cast and vid not in cast:
                continue
            new = list(dict.fromkeys(new))
            if new != cast:
                chunks[i]["cast"] = new
                changed.append(i)
    return changed
