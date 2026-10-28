"""Render contract (owner 2026-10-28: "the pipeline must be robust enough to take care of such things automatically").

Checked after the cast is built and BEFORE any scene is drawn. Each item below cost hours of wrong GPU work this week
because nothing looked until the end:
  * Arjuna: the life-stage step crashed ("'' is not in list"), the error sat in a report, and all 23 scenes of the
    48-year-old Arjuna were drawn with the young prince.
  * Vishwamitra: a 26-character cast id matched nothing in the stills request; the Studio rejected part 2 hours in.
  * Chitrangada: a cast member's portrait was missing/bad and the stills copied whatever reference was left.

check() returns the problems (empty = the plan is drawable as written). The pipeline repairs once (cast rebuilt) and
otherwise holds the story with the exact reasons instead of drawing it wrong.
"""
from pathlib import Path

# report keys of cast_builder.build that mean a part of the cast was not built (likeness_error is advisory: the
# look-alike check only improves portraits that already exist)
BLOCKING_ERRORS = ("age_variants_error", "build_error", "portrait_qc_error")


def _parts(story: dict, chunks: list) -> list:
    from services.limits import PART_SCENES
    if len(chunks) <= PART_SCENES:
        return [(0, story)]
    return [(p, {**story, "script": {**(story.get("script") or {}), "chunks": chunks[p * PART_SCENES:(p + 1) * PART_SCENES]}})
            for p in range((len(chunks) + PART_SCENES - 1) // PART_SCENES)]


def check(story: dict, chunks: list, channel: dict = None, report: dict = None) -> list:
    """Problems that would make the render draw something other than the script says. Pure: reads files, writes none.
    report: the cast build that just ran (story.media.cast_build may be an older one)."""
    from services import studio_local
    from services.generation import ProviderFailure
    from services.limits import PART_SCENES
    problems = []
    chars = {c.get("id"): c for c in story.get("characters") or [] if isinstance(c, dict) and c.get("id")}
    refs = story.get("library_refs") or {}

    # 1. the cast was built completely (an error inside the cast builder used to be a line in a report)
    report = report if report is not None else ((story.get("media") or {}).get("cast_build") or {})
    for key in BLOCKING_ERRORS:
        if report.get(key):
            problems.append(f"cast setup failed ({key.replace('_', ' ')}): {str(report[key])[:160]}")

    # 2. every cast member of every scene has a portrait on disk
    used = {}
    for i, ch in enumerate(chunks):
        for cid in (ch.get("cast") or []) if isinstance(ch, dict) else []:
            used.setdefault(cid, []).append(i + 1)
    for cid, scenes in used.items():
        if cid not in chars:
            continue  # reported by the stills request check below
        p = refs.get(cid)
        if not (p and Path(p).is_file()):
            problems.append(f"{chars[cid].get('name') or cid} has no portrait (scenes {scenes[:8]})")

    # 3. a life stage the story declares is drawn and actually used in its scenes
    for vid, scenes in (story.get("age_states") or {}).items():
        v = chars.get(vid)
        if not v:
            problems.append(f"age stage {vid} is planned but is not a character of the story")
            continue
        base = v.get("age_of") or v.get("form_of")
        if not (refs.get(vid) and Path(refs[vid]).is_file()):
            problems.append(f"{v.get('name') or vid} (stage of {base}) has no portrait — its {len(scenes)} scene(s) "
                            "would be drawn at the wrong age")
        wrong = [i + 1 for i in scenes if i < len(chunks) and isinstance(chunks[i], dict)
                 and base in (chunks[i].get("cast") or []) and vid not in (chunks[i].get("cast") or [])]
        if wrong:
            problems.append(f"scenes {wrong[:10]}{'…' if len(wrong) > 10 else ''} cast {base} where the story has "
                            f"{v.get('name') or vid}")

    # 4. the stills request the Studio will receive is valid for every part (cast ids resolve, prompts in bounds)
    for part, ps in _parts(story, chunks):
        try:
            studio_local.build_request(ps, channel or {}, f"preflight_{story.get('_id')}_{part}")
        except ProviderFailure as e:
            msg = str(e)
            if part:  # the request numbers scenes within the part
                import re
                msg = re.sub(r"Scene (\d+)", lambda m: f"Scene {int(m.group(1)) + part * PART_SCENES}", msg)
            problems.append(f"stills request: {msg[:200]}")
        except Exception as e:
            problems.append(f"stills request could not be built: {str(e)[:200]}")
    return problems
