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

MODEL = os.environ.get("FRAME_TEXT_MODEL", "gemma4:26b")  # MoE (~4B active): fast even when partly on the CPU
VERSION = "ft2"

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
5. Keep the setting, light, mood and props. Max 45 words. Present tense.

Shot: {text}

Return JSON only: {{"visual": "...", "crowd": false}}"""

SCHEMA = {"type": "object", "required": ["visual", "crowd"],
          "properties": {"visual": {"type": "string"}, "crowd": {"type": "boolean"}}}


def framing(chunk: dict) -> str:
    shot = str(chunk.get("shot") or "").lower()
    if shot == "extreme_close":
        return "extreme close-up"
    if shot == "close":
        return "close-up"
    if shot in ("wide", "full", "establishing", "aerial", "high_angle"):
        return "wide"
    return "medium"


def _source(chunk: dict) -> str:
    text = str(chunk.get("visual") or "").strip() or str(chunk.get("video_prompt") or "")
    return re.split(r"\bStaging:", text)[0].strip()


def _named(name: str, text: str) -> bool:
    """'King Muchukunda' counts as named by 'Muchukunda'; 'Lord Krishna' by 'Krishna'."""
    low = text.lower()
    words = [w for w in re.findall(r"[\w-]+", name.lower()) if w not in ("king", "lord", "queen", "sage", "the")]
    return any(w in low for w in words) or name.lower() in low


async def apply(story: dict, chunks: list) -> list:
    """Write image_prompt (+ crowd) for every chunk that has none from this version. Returns the changed indexes.
    A failed rewrite leaves that chunk on its original text (the stills still run)."""
    from services import llm
    names = {c.get("id"): c.get("name") for c in story.get("characters") or []}
    changed = []
    for i, ch in enumerate(chunks or []):
        if not isinstance(ch, dict) or ch.get("frame_text") == VERSION:
            continue
        src = _source(ch)
        if not src:
            continue
        cast_names = [names.get(x) or x for x in ch.get("cast") or []]
        cast = ", ".join(cast_names) or "(none)"
        prompt, visual, out = PROMPT.format(framing=framing(ch), cast=cast, text=src), "", {}
        for attempt in range(2):
            try:
                out = await llm.ask_json("You write precise still-image descriptions. JSON only.", prompt,
                                         session="frame-text", model=MODEL, retries=1)
            except Exception as e:
                print(f"[frame_text] scene {i + 1}: rewrite failed, original text kept ({str(e)[:160]})", flush=True)
                break
            visual = str((out or {}).get("visual") or "").strip()
            # 6/43 bench rewrites dropped a cast member (Krishna from "Muchukunda looks up at Krishna"): a missing
            # character loses his reference picture's purpose — ask once more, then keep the original text
            missing = [n for n in cast_names if not _named(n, visual)]
            if not missing and len(visual.split()) >= 6:
                break
            prompt += (f"\n\nYour previous answer left out {', '.join(missing)}. Every listed character must be "
                       "visible and named." if missing else "")
            visual = ""
        if not visual:
            continue
        ch["image_prompt"] = visual
        ch["crowd"] = bool((out or {}).get("crowd"))
        ch["frame_text"] = VERSION
        changed.append(i)
    return changed
