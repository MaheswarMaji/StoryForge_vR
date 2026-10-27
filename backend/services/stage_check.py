"""Scene-level life-stage check (owner 2026-10-26: "add the scene check"): is each character in a still drawn at the
age the story says, and not as somebody else?

Why a second signal besides face identity: on Yayati's stills ArcFace put the black-bearded "old" Yayati (young beard
under white hair — the stills model blending his two portraits) closest to Old Yayati all the same (0.56-0.72): it
measures face geometry, not hair colour. What separates them is the beard: share of white/grey pixels below the face —
good old Yayati 0.40-0.62, black-beard blends 0.04-0.17 (scenes 17, 23, 24), partial blends 0.42-0.48 (19, 22).
Faces under 80 px wide gave unreliable identity (kneeling Yayati scored closest to the sage) and are not judged.

Calibration (2026-10-26, 23 faces in Yayati scenes 13-24): OLD_WHITE_MIN 0.30, YOUNG_WHITE_MAX 0.25, MIN_FACE_PX 80.
"""
import colorsys
import os
from pathlib import Path

OLD_WHITE_MIN = float(os.environ.get("STAGE_OLD_WHITE_MIN", "0.30"))
YOUNG_WHITE_MAX = float(os.environ.get("STAGE_YOUNG_WHITE_MAX", "0.25"))
MIN_FACE_PX = int(os.environ.get("STAGE_MIN_FACE_PX", "80"))


def stage(c: dict) -> str:
    s = str(c.get("stage") or "")
    if not s and c.get("age_of") and str(c.get("id", "")).endswith("_old"):
        s = "old"
    return s.split("_")[0]


def _white(img, box) -> float:
    b = [max(0, int(box[0])), max(0, int(box[1])), min(img.width, int(box[2])), min(img.height, int(box[3]))]
    if b[2] - b[0] < 4 or b[3] - b[1] < 4:
        return None
    px = list(img.crop(b).resize((40, 40)).get_flattened_data() if hasattr(img, "get_flattened_data")
              else img.crop(b).resize((40, 40)).getdata())
    n = 0
    for r, g, bl in px:
        _h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, bl / 255)
        n += v > 0.62 and s < 0.22
    return round(n / len(px), 2)


def white_ratio(img, box, male: bool) -> float:
    """White/grey share of the beard (men) or the hair above the face (women)."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    region = (x0 + 0.15 * w, y0 + 0.72 * h, x1 - 0.15 * w, y1 + 0.45 * h) if male else \
        (x0 - 0.1 * w, y0 - 0.45 * h, x1 + 0.1 * w, y0 + 0.05 * h)
    return _white(img, region)


def check(story: dict, chunk: dict, frame: Path, portrait) -> dict:
    """{"ok", "problems": [{character, box, why}]} for the stage-bearing characters of one still. portrait(cid) → path."""
    from PIL import Image
    from services import face_id
    from services.cast_design import gender, HAIR_WORDS
    chars = {c.get("id"): c for c in story.get("characters") or [] if isinstance(c, dict)}
    cast = [chars[x] for x in chunk.get("cast") or [] if x in chars]
    family = {}  # base id -> {stage id: character} for everyone in the cast with more than one age
    for c in story.get("characters") or []:
        base = c.get("age_of") or c.get("id")
        family.setdefault(base, {})[c.get("id")] = c
    staged = [c for c in cast if len(family.get(c.get("age_of") or c.get("id"), {})) > 1]
    if not staged:
        return {"ok": True, "skipped": "no character with life stages in this scene"}
    ports = {}
    for c in cast:
        for cid in family.get(c.get("age_of") or c.get("id"), {c.get("id"): c}):
            p = portrait(cid)
            if p and Path(p).is_file():
                ports[cid] = str(p)
    if not ports:
        return {"ok": True, "skipped": "no portraits"}
    emb = face_id.embeddings(list(ports.values()))
    pv = {cid: emb.get(p) for cid, p in ports.items() if emb.get(p)}
    found = face_id.faces([frame]).get(str(frame), [])
    img = Image.open(frame).convert("RGB")
    dot = lambda a, b: sum(x * y for x, y in zip(a, b))
    problems, used = [], set()
    for c in staged:
        base = c.get("age_of") or c.get("id")
        mine = [cid for cid in family[base] if cid in pv]
        cands = [(max(dot(f["emb"], pv[cid]) for cid in mine), k, f) for k, f in enumerate(found)
                 if k not in used and f["box"][2] - f["box"][0] >= MIN_FACE_PX] if mine else []
        if not cands:
            continue  # too small / not detected: not judged
        sim, k, f = max(cands, key=lambda x: x[0])
        used.add(k)
        st = stage(c) or "base"
        male = gender(c) != "f"
        if male and st == "old" and not HAIR_WORDS.search(str(c.get("description") or "")) and "beard" not in \
                str(c.get("description") or "").lower():
            male = False  # no beard in his look: judge the hair
        wr = white_ratio(img, f["box"], male)
        if wr is None:
            continue
        if st == "old" and wr < OLD_WHITE_MIN:
            problems.append({"character": c.get("id"), "box": f["box"], "white": wr,
                             "why": f"{c.get('name')} is drawn younger than the story says (white {'beard' if male else 'hair'} "
                                    f"{wr:.2f} < {OLD_WHITE_MIN})"})
        elif st in ("base", "youth", "child", "adult") and wr > YOUNG_WHITE_MAX and \
                any(stage(o) == "old" for o in family[base].values()):
            problems.append({"character": c.get("id"), "box": f["box"], "white": wr,
                             "why": f"{c.get('name')} is drawn older than the story says (white {wr:.2f} > {YOUNG_WHITE_MAX})"})
    return {"ok": not problems, "problems": problems}
