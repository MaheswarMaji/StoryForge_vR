"""One frozen moment per still (calibration 2026-10-23).

Shot text is written for a moving clip — "Krishna running toward the mountains, close on his confident face", "enters
the cave, sets down his sword and slowly lies down", "montage of battles as seasons change". Qwen-Image-Edit draws ALL
of it at once: a giant face beside a small full-body figure (collage), the same king two or three times, panels, and
extra people implied by the text ("the two runners"). On the owner's Muchukunda package only 23/43 first-pass stills
were clean (7 collages, 7 with extra people, 2 duplicates, 1 panel strip).

Before stills, each shot's text becomes ONE still-image description that fits its framing (close-up = face, hands or
one object), names only the scene's cast as people and flags a legitimate crowd. The result goes to chunk["image_prompt"]
(the stills request prefers it over "visual"); the clip prompt (video_prompt) is untouched.
"""
import os
import re

# fits the A2 whole (16 tok/s); gemma4:26b only partly fitted and crawled at 0.2-3 tok/s (calibration 2026-10-24)
MODEL = os.environ.get("FRAME_TEXT_MODEL", "gemma3:12b")
# a still that FAILED review is rewritten by the larger writer (owner 2026-10-28: rebuilds escalate to larger models);
# gemma3:27b is the script model, proven on these texts
REPAIR_MODEL = os.environ.get("FRAME_TEXT_REPAIR_MODEL", "gemma3:27b")
VERSION = "ft6"  # ft6 2026-10-26: unnamed people resolved, shot labels stripped, abstract clip prompts made concrete

PROMPT = """You turn a film shot description into ONE still image description for an image generator.
Rules:
1. ONE frozen moment. If the text describes a sequence (enters..., then..., slowly lies down; A, then B), keep only the single most dramatic moment.
2. Fit the framing "{framing}":
   - close-up / extreme close-up: describe only what is visible in a tight frame — face, eyes, expression, hands or one object. No running, walking, feet, full body, crowds or wide scenery.
   - medium: figures from the waist up.
   - wide / full / establishing: full figures in the setting.
3. Never a montage, time-lapse, split screen, panels or several moments — pick one representative image.
4. People: EVERY one of these characters must be visible and named: {cast}. With two characters in a close-up, frame
   both faces together (close two-shot). No one else may appear. Remove every other person (runners, onlookers, soldiers) unless the moment is impossible without them; then set "crowd": true and say "distant crowd".
   If the cast is empty, describe the place only, with no people unless a crowd is the subject (then "crowd": true).
5. Start with the framing ("Close-up of ...", "Medium shot of ...", "Wide shot of ..."). Say "two-shot" only when two
   characters are listed. Describe where each listed character is and what they do in that one moment.
6. Keep the setting, light, mood and props. Max 45 words. Present tense.

Examples
- framing close-up, cast Kalayavana, shot "Tight close-up of Kalayavana's enraged face as he runs, dust rising under his feet"
  → "Close-up of Kalayavana's enraged face, eyes blazing, mouth open in a roar, dust drifting in the harsh light behind him."
- framing wide, cast Muchukunda, shot "Muchukunda enters a cave, sets his sword against the wall and slowly lies down"
  → "Wide shot of a quiet mountain cave: King Muchukunda lies asleep on a stone platform, his sword and bow leaning against the rock wall."
- framing close-up, cast Muchukunda, shot "Montage of battles as seasons change; his eyes grow exhausted"
  → "Close-up of King Muchukunda's exhausted face, battle-scarred armour at his shoulders, smoke drifting behind him."

Shot: {text}

Return JSON only: {{"visual": "...", "crowd": false}}"""

SCHEMA = {"type": "object", "required": ["visual", "crowd"],
          "properties": {"visual": {"type": "string"}, "crowd": {"type": "boolean"}}}


def framing(chunk: dict) -> str:
    shot = str(chunk.get("shot") or "").lower()
    if shot in ("close", "extreme_close") and len(chunk.get("cast") or []) >= 2:
        # two faces in a close-up became collages (two giant faces + a third element, bench 2026-10-24); a medium
        # two-shot keeps both readable
        return "medium"
    if shot == "extreme_close":
        return "extreme close-up"
    if shot == "close":
        return "close-up"
    if shot in ("wide", "full", "establishing", "aerial", "high_angle"):
        return "wide"
    return "medium"


# the multi-shot split's labels ("— the whole scene and its setting", "— King Yayati in the moment of action",
# "— Puru's face and shock") are instructions to the splitter, not part of the picture (22 of Yayati's 45 visuals)
SHOT_LABEL = re.compile(r"\s+—\s+(the whole scene and its setting|[^—.]{1,60} in the moment of action|[^—.]{1,60}'s face and[^—]*)\s*$", re.I)
# people the writer may add without naming them; with crowd=false the stills prompt then says "Nobody else in the
# picture" next to "surrounded by beautiful women" — the contradiction behind Yayati scene 33's four failed redraws
PEOPLE = re.compile(r"\b(women|woman|men|man|girls?|boys?|dancers?|maidens?|courtiers?|courtesans?|servants?|maids?|"
                    r"attendants?|guards?|soldiers?|priests?|high priest|brahmins?|sages?|villagers?|citizens?|people|"
                    r"crowd|onlookers?|musicians?|children|child|ministers?|followers?|devotees?|guests?|figures?|"
                    r"strangers?|warriors?|hunters?|merchants?|subjects)\b", re.I)
# a clip prompt that tells instead of shows ("Show Yayati's acceptance…", "Use visual effects to show…")
ABSTRACT = re.compile(r"^\s*(show|highlight|use |emphasi[sz]e|depict the|convey|capture|focus on|illustrate|portray|"
                      r"express|demonstrate|reflect)\b", re.I)


def _source(chunk: dict) -> str:
    text = str(chunk.get("visual") or "").strip() or str(chunk.get("video_prompt") or "")
    return SHOT_LABEL.sub("", re.split(r"\bStaging:", text)[0].strip()).strip()


def extras_named(visual: str, cast_names: list) -> list:
    """Unnamed people in a frame text (not part of a cast member's name: 'Sage Shukracharya' is not 'a sage')."""
    low = visual.lower()
    for n in cast_names:
        low = low.replace(str(n).lower(), " ")
    return sorted({m.group(0).lower() for m in PEOPLE.finditer(low)})


MOTION = re.compile(r"\b(run|runs|running|ran|walk|walks|walking|stride|strides|striding|chase|chases|chasing|flee|"
                    r"flees|fleeing|lunge|lunges|lunging|march|marches|marching)\b")
LIMBS = re.compile(r"\b(feet|foot|legs|full[- ]body|head to toe|crowd|army|soldiers)\b")
SEQUENCE = re.compile(r"\b(then|afterwards|after that|before \w+ing|until|slowly (lies|sits|rises|stands)|begins? to|starts? to)\b|"
                      r", and (then )?\w+s\b")
PANELS = re.compile(r"\b(montage|time-?lapse|split[- ]screen|panels?|sequence of|series of|two suns|twin suns|double "
                    r"(sun|sunset|sunrise)|suns rise|several moments)\b")


def violations(fr: str, visual: str, n_cast: int) -> list:
    """Rule breaks a code check can see in a frame text (the 12B writer is fast but loose: 'close-up … he runs, dust
    around his feet' is exactly the text that made Qwen paint a face plus a full body — bench 2026-10-24)."""
    low = visual.lower()
    out = []
    if fr in ("close-up", "extreme close-up"):
        if MOTION.search(low):
            out.append("a close-up cannot show running or walking — show the face/expression only")
        subject = re.match(r"(extreme )?close-?up (shot )?(of|on) ([\w'’ -]{0,40})", low)
        if fr == "close-up" and LIMBS.search(low) and not (subject and LIMBS.search(subject.group(4))):
            out.append("a close-up shows only the face, hands or one object — no feet, legs, full body or crowds")
    if SEQUENCE.search(low):
        out.append("describe ONE frozen moment, not a sequence of actions")
    if PANELS.search(low):
        out.append("one single image — no montage, time-lapse, panels or several moments")
    if n_cast < 2 and "two-shot" in low:
        out.append('"two-shot" is only for two characters')
    return out


def _named(name: str, text: str) -> bool:
    """'King Muchukunda' counts as named by 'Muchukunda'; 'Lord Krishna' by 'Krishna'."""
    low = text.lower()
    words = [w for w in re.findall(r"[\w-]+", name.lower()) if w not in ("king", "lord", "queen", "sage", "the")]
    return any(w in low for w in words) or name.lower() in low


BATCH_PROMPT = """You turn film shot descriptions into still image descriptions for an image generator — one per scene.
For EVERY scene below write ONE still image description following these rules:
1. ONE frozen moment: if the shot describes a sequence, keep only its single most dramatic moment.
2. Fit the scene's framing — close-up / extreme close-up: only what a tight frame shows (face, eyes, expression, hands
   or one object; no running, walking, feet, full body, crowds or wide scenery); medium: figures from the waist up;
   wide: full figures in the setting.
3. Never a montage, time-lapse, split screen, panels or several moments.
4. EVERY character listed for the scene must be visible and named, and NO ONE ELSE may appear — no other story
   character, no unnamed onlookers, soldiers or servants — unless the moment is impossible without them; then write
   "distant crowd" and set "crowd": true. With an empty cast describe the place only.
5. Start with the framing ("Close-up of …", "Medium shot of …", "Wide shot of …"); say "two-shot" only for exactly two
   characters. Say where each character is and what they do in that one moment. Keep setting, light, mood and props.
6. Max 45 words each, present tense, English.

SCENES:
{scenes}

Return JSON only: {{"scenes": [{{"index": <scene index>, "visual": "...", "crowd": false}}, ...one per scene]}}"""


async def _gemini_batch(story: dict, chunks: list, todo: list, names: dict, feedback: str = "") -> dict:
    """{scene index: (visual, crowd)} from ONE Gemini call for all pending scenes (owner 2026-11-07: everything textual
    from Gemini). Unavailable / quota spent → {} and the local per-scene writer does it as before."""
    from services import director
    rows = []
    for i in todo:
        ch = chunks[i]
        rows.append(f'- index {i}: framing "{framing(ch)}"; cast: '
                    f'{", ".join(names.get(x) or x for x in ch.get("cast") or []) or "(none)"}; shot: {_source(ch)}')
    prompt = BATCH_PROMPT.format(scenes="\n".join(rows))
    if feedback:
        prompt += (f"\n\nThe last picture drawn from this shot failed review: {feedback}. Write the moment so it cannot "
                   "happen again.")
    try:
        out = await director.ask(prompt,
                                 system="You write precise still-image descriptions. JSON only.",
                                 local_session="frame-text", require_cloud=True, local=False)
    except Exception as e:
        print(f"[frame_text] Gemini batch unavailable ({str(e)[:120]}) — local per-scene writer", flush=True)
        return {}
    got = {}
    for r in (out or {}).get("scenes") or []:
        try:
            got[int(r.get("index"))] = (str(r.get("visual") or "").strip(), bool(r.get("crowd")))
        except (TypeError, ValueError):
            continue
    return got


async def apply(story: dict, chunks: list, only=None, feedback: str = "", model: str = "") -> list:
    """Write image_prompt (+ crowd) for every chunk that has none from this version (or the `only` indexes, always).
    Returns the changed indexes. A failed rewrite leaves that chunk on its original text (the stills still run).
    feedback: why the previous still failed (the scene review's own words) — used when the ladder repairs a text.
    Without feedback, all pending scenes are first written by Gemini in one call; each answer must pass the same code
    checks as the local writer's, and a scene that does not (or every scene, without Gemini) goes the local way."""
    from services import llm, scene_direction
    names = {c.get("id"): c.get("name") for c in story.get("characters") or []}
    changed = []
    todo = [i for i, ch in enumerate(chunks or []) if isinstance(ch, dict) and _source(ch)
            and not ((only is None and ch.get("frame_text") == VERSION) or (only is not None and i not in only))]
    # a review-driven rewrite (the frame_gate ladder) also goes to Gemini first, with the review's findings: on the
    # shared CPU the larger local writer waited over an hour for its slot while the render — and the GPU — stood still
    # (Manivati scene 31, 2026-11-07); the same code checks decide, the local writer stays the fallback
    batch = await _gemini_batch(story, chunks, todo, names, feedback) if todo and not model else {}
    for i, ch in enumerate(chunks or []):
        if not isinstance(ch, dict) or (only is None and ch.get("frame_text") == VERSION) or \
                (only is not None and i not in only):
            continue
        src = _source(ch)
        if not src:
            continue
        cast_names = [names.get(x) or x for x in ch.get("cast") or []]
        cast = ", ".join(cast_names) or "(none)"
        if i in batch:
            visual, crowd = batch[i]
            if acceptable(story, ch, visual, crowd):
                _set(ch, visual, crowd or bool(extras_named(visual, cast_names)))
                changed.append(i)
                continue
        prompt, visual, out = PROMPT.format(framing=framing(ch), cast=cast, text=src), "", {}
        if feedback:
            prompt += f"\n\nThe last picture drawn from this shot failed review: {feedback}. Write the moment so it cannot happen again."
        for attempt in range(3):
            try:
                out = await llm.ask_json("You write precise still-image descriptions. JSON only.", prompt,
                                         session="frame-text", model=model or (REPAIR_MODEL if feedback else MODEL),
                                         retries=1)
            except Exception as e:
                print(f"[frame_text] scene {i + 1}: rewrite failed, original text kept ({str(e)[:160]})", flush=True)
                break
            visual = str((out or {}).get("visual") or "").strip()
            # 6/43 bench rewrites dropped a cast member (Krishna from "Muchukunda looks up at Krishna"): a missing
            # character loses his reference picture's purpose — ask once more, then keep the original text
            missing = [n for n in cast_names if not _named(n, visual)]
            # a story character outside this scene's cast ("Beside him, Kalayavana" in a Krishna-only shot) has no
            # reference picture here and no place in the identity line — the model made a collage (bench scene 5)
            others = [names.get(x) or x for x in scene_direction.mentioned(story, visual) if x not in (ch.get("cast") or [])]
            broken = violations(framing(ch), visual, len(cast_names))
            extra = extras_named(visual, cast_names) if not (out or {}).get("crowd") else []
            if extra:
                broken.append(f"it shows people who are not in the cast ({', '.join(extra)}): remove them, or — only if the "
                              "moment needs them — keep them as a distant background crowd and set \"crowd\": true")
            if not missing and not others and not broken and len(visual.split()) >= 6:
                break
            if broken:
                prompt += "\n\nYour previous answer broke these rules: " + "; ".join(broken) + ". Rewrite it."
            if missing:
                prompt += (f"\n\nYour previous answer left out {', '.join(missing)}. Every listed character must be "
                           "visible and named.")
            if others:
                prompt += f"\n\nYour previous answer included {', '.join(others)}, who is not in this shot. Remove them."
            visual = ""
        if not visual:
            continue
        # people the text still names are meant to be drawn: never pair them with "Nobody else in the picture"
        _set(ch, visual, bool((out or {}).get("crowd")) or bool(extras_named(visual, cast_names)))
        changed.append(i)
    return changed


def acceptable(story: dict, ch: dict, visual: str, crowd: bool) -> bool:
    """The code checks a cloud-written still text must pass (Gemini batch here, Gemini repair in pipeline): every cast
    member named, no other story character, framing rules, one moment, unnamed people only as a declared crowd."""
    from services import scene_direction
    names = {c.get("id"): c.get("name") for c in story.get("characters") or []}
    cast_names = [names.get(x) or x for x in ch.get("cast") or []]
    # outsiders are looked for AFTER the cast's own names are taken out: "Child Manasa Devi" (cast) read as the adult
    # "Manasa Devi" (not in the scene) and every Gemini text for that scene was refused (2026-11-21)
    rest = visual
    for n in sorted(cast_names, key=len, reverse=True):
        rest = re.sub(re.escape(str(n)), " ", rest, flags=re.I)
    return (len(visual.split()) >= 6 and not [n for n in cast_names if not _named(n, visual)]
            and not [x for x in scene_direction.mentioned(story, rest) if x not in (ch.get("cast") or [])]
            and not violations(framing(ch), visual, len(cast_names))
            and (crowd or not extras_named(visual, cast_names)))


def _set(ch: dict, visual: str, crowd: bool):
    ch["image_prompt"] = visual
    ch["crowd"] = crowd
    ch["frame_text"] = VERSION
    # the clip prompt follows the picture when it only told what to convey ("Show Yayati's acceptance…")
    vp = str(ch.get("video_prompt") or "")
    if ABSTRACT.search(vp):
        staging = re.search(r"\bStaging:.*", vp, re.S)
        ch["video_prompt_original"] = vp
        ch["video_prompt"] = visual + (" " + staging.group(0) if staging else "")
