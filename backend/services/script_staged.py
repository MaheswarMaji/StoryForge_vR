"""Long scripts written in two checked stages by a local model (calibration 2026-10-24).

Asked for 35-48 scenes in ONE reply, gemma3:12b told the whole Garuda story in 11 scenes (twist, climax, lessons) and
padded the rest with filler ("inside the palace, servants were ready… music was playing… lamps were lit…") before
telling twist, climax and lesson a second time — the failure behind the Nahusha and first Muchukunda videos. gemma3:27b
on the shared CPU needed 28 min for the cast alone and looped for hours on the script.

1. OUTLINE — exactly N one-line events in story order (hook first, twist ~70 %, climax ~85 %, 1-2 lessons last),
   checked by code: count, beat order, lesson count, no repeated event, cast ids from the roster. Retried with the
   broken rules named.
2. SECTIONS — the outline is expanded ~8 scenes at a time into narration + visuals, with the full outline and the
   lines already written as context; checked for count, length and repeats.
Each call is short, so a model that fits the GPU whole writes a 7-minute script in minutes.
"""
import json
import re

from services import render_opts, sfx, shots
from services.llm import ask_json

BEATS = ["hook", "story", "action", "twist", "climax", "lesson"]
SECTION = 8


def _words(text: str) -> set:
    return {w for w in re.findall(r"\w+", str(text or "").lower()) if len(w) > 2}


def _similar(a: str, b: str) -> float:
    """Same measure as the script gate (tasks._script_quality_issues: SequenceMatcher > 0.8 is a repeat). A word-overlap
    measure flagged most Hindi lines as repeats because they share the names Garuda / Hanuman / Krishna (2026-10-24)."""
    import difflib
    a, b = " ".join(str(a or "").lower().split()), " ".join(str(b or "").lower().split())
    return difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def fix_structure(scenes: list) -> list:
    """Deterministic repairs a small model keeps getting wrong: only the last 1-2 'lesson' beats stay lessons (earlier
    ones are story), scene 1 is the hook."""
    if not scenes:
        return scenes
    last = [i for i, s in enumerate(scenes) if s.get("beat") == "lesson"][-2:]
    for i, s in enumerate(scenes):
        if s.get("beat") == "lesson" and (i not in last or i < len(scenes) - 2):
            s["beat"] = "story"
        if i == 0:
            s["beat"] = "hook"
        elif s.get("beat") == "hook":
            s["beat"] = "story"
    if not any(s.get("beat") == "lesson" for s in scenes):
        scenes[-1]["beat"] = "lesson"
    return scenes


def outline_schema(n: int) -> dict:
    return {"type": "object", "required": ["title_hindi", "title_english", "scenes"], "properties": {
        "title_hindi": {"type": "string", "maxLength": 120},
        "title_english": {"type": "string", "maxLength": 90},
        "scenes": {"type": "array", "minItems": max(3, int(n * 0.85)), "maxItems": int(n * 1.15) + 1, "items": {
            "type": "object", "required": ["beat", "event", "cast"], "properties": {
                "beat": {"type": "string", "enum": BEATS},
                "event": {"type": "string", "maxLength": 170},
                "cast": {"type": "array", "maxItems": 4, "items": {"type": "string", "maxLength": 40}}}}}}}


def outline_issues(out: dict, n: int, roster_ids: list) -> list:
    sc = (out or {}).get("scenes") or []
    issues = []
    if not int(n * 0.85) <= len(sc) <= int(n * 1.15) + 1:
        issues.append(f"there must be {n} scenes (you wrote {len(sc)})")
    beats = [str(s.get("beat")) for s in sc]
    if beats and beats[0] != "hook":
        issues.append("scene 1 must be the hook")
    lessons = [i for i, b in enumerate(beats) if b == "lesson"]
    if not lessons or len(lessons) > 2 or (lessons and lessons[0] < len(sc) - 2):
        issues.append("exactly 1-2 lesson scenes, and only as the LAST scenes")
    if "twist" not in beats or "climax" not in beats:
        issues.append("the story needs a twist scene and a climax scene")
    elif beats.index("twist") > max(i for i, b in enumerate(beats) if b == "climax"):
        issues.append("the twist must come before the climax")
    elif beats.index("twist") < len(sc) * 0.45:
        issues.append(f"the twist comes too early (scene {beats.index('twist') + 1}); place it around scene {int(len(sc) * 0.7)}")
    for i, s in enumerate(sc):
        for j in range(i):
            if _similar(s.get("event"), sc[j].get("event")) > 0.75:
                issues.append(f"scene {i + 1} repeats scene {j + 1} — every scene must be a NEW event")
                break
    if roster_ids:
        bad = sorted({c for s in sc for c in s.get("cast") or [] if c not in roster_ids})
        if bad:
            issues.append(f"cast ids {bad} are not in the roster; use only {roster_ids}")
    return issues[:8]


def section_issues(chunks: list, want: int, earlier: list) -> list:
    issues = []
    if len(chunks) != want:
        issues.append(f"write exactly {want} scenes (you wrote {len(chunks)})")
    for k, c in enumerate(chunks):
        vo = str(c.get("voiceover") or "")
        if len(vo.split()) < 12:
            issues.append(f"scene {k + 1}: narration must be one or two full sentences of 18-28 words")
        for e in earlier + [str(x.get("voiceover") or "") for x in chunks[:k]]:
            if _similar(vo, e) > 0.8:
                issues.append(f"scene {k + 1} repeats an earlier line — say something new")
                break
    return issues[:6]


async def write(story: dict, channel: dict, target_seconds: int, roster: list, lang_name: str, nudge: str = "") -> dict:
    from services.agents import source_identity_block as agents_source_identity  # book source + verbatim lines
    # ~10 s of narration per scene at normal speed; a faster channel voice (owner 2026-12-04: 1.2x) speaks a scene in
    # less, so more scenes fill the same length — never past the render limit (render_chunks drops scenes beyond it)
    from services.limits import MAX_SCENES
    speed = max(0.8, min(1.5, float((channel or {}).get("voice_speed") or 1.0)))
    n = max(3, min(MAX_SCENES, round(target_seconds * speed / 10)))
    roster_ids = [c.get("id") for c in roster or [] if isinstance(c, dict) and c.get("id")]
    cast_lines = "\n".join(f"- {c.get('id')}: {c.get('name')} — {str(c.get('description') or '')[:160]}" for c in roster or [])
    source = (story.get("source_text") or "").strip()
    about = {k: story.get(k) for k in ("title_english", "title_hindi", "characters", "setting", "conflict", "twist",
                                        "climax", "resolution", "moral", "emotional_tone") if story.get(k)}
    # a book story's own pages go in WHOLE (owner 2026-12-04: "send whole story … it should reveal the whole of the
    # selected stories"): at 8,000 chars a 4-9 page Bhagwat episode lost its later events and ending
    cap = 24000 if story.get("book_id") else 8000
    plan = story.get("bhagwat_plan") or {}
    events = "; ".join(plan.get("key_events") or [])
    base = (f"STORY: {json.dumps(about, ensure_ascii=False, default=str)[:3000]}\n"
            + (f"SOURCE (follow its facts faithfully; tell the WHOLE episode through its ending):\n{source[:cap]}\n"
               if source else "")
            + (f"KEY EVENTS that must all be told, in order: {events}\n" if events else "")
            + f"CHARACTERS (cast ids):\n{cast_lines or '- (none)'}\n"
            + agents_source_identity(story))

    # 1. outline
    from services import channel_learning
    learn_block = await channel_learning.prompt_block(("hook", "script", "length", "title"))
    prompt = f"""{base}
Write the OUTLINE of a {target_seconds}-second Hindi mythology video: EXACTLY {n} scenes of ~10 seconds, in story order.
Each scene: beat ({'|'.join(BEATS)}), event (ONE new event in one English sentence: who does what), cast (ids visible).
Rules: scene 1 = hook (a shocking question or moment). Tell the WHOLE episode in rich detail — setting, motives, rising
conflict, setbacks, turns. Every scene is a NEW event that moves the story forward; never repeat or summarise. The twist
around scene {int(n * 0.7)}, the climax around scene {int(n * 0.85)}, then 1-2 lesson scenes as the very last scenes. A
new question or surprise every ~6 scenes keeps viewers watching. Also give title_hindi and title_english (curious, with a
famous name, under 70 characters).{nudge}
{learn_block}Return JSON only."""
    out, issues = {}, []
    for attempt in range(3):
        out = await ask_json("You are a master story editor for Hindi mythology videos. JSON only.", prompt,
                             session="script-outline", retries=1)
        fix_structure((out or {}).get("scenes") or [])
        issues = outline_issues(out, n, roster_ids)
        print(f"[script] outline attempt {attempt + 1}: {len((out or {}).get('scenes') or [])} scenes, "
              f"{issues or 'ok'}", flush=True)
        if not issues:
            break
        prompt += "\n\nYour previous outline broke these rules: " + "; ".join(issues) + ". Write it again."
    scenes = (out or {}).get("scenes") or []
    if not scenes:
        raise ValueError("outline stage returned no scenes")

    # 2. sections
    numbered = "\n".join(f"{i + 1}. [{s.get('beat')}] {s.get('event')}" for i, s in enumerate(scenes))
    chunks = []
    for start in range(0, len(scenes), SECTION):
        part = scenes[start:start + SECTION]
        earlier = [str(c.get("voiceover") or "") for c in chunks]
        sprompt = f"""{base}
FULL OUTLINE:
{numbered}

Already narrated (last lines): {json.dumps(earlier[-3:], ensure_ascii=False)}

Now write scenes {start + 1}-{start + len(part)} — exactly {len(part)} scenes, one per outline line, in order. Each scene:
- "voiceover": {lang_name} narration, one or two complete sentences, 18-28 words, telling THAT scene's event vividly
  (dialogue welcome). Never repeat an earlier line or idea; no preaching except in lesson scenes.
- "visual": one-line English summary of the frame; "video_prompt": detailed English prompt of THIS moment — who is where,
  pose, action, setting, light; name characters, do not describe their faces.
- "beat" and "cast" exactly as in the outline; {shots.prompt_menu()}; {sfx.prompt_menu()}; "emotion"; "music_mood".
Visual style: {render_opts.art_style(story, channel)}. Return JSON only: {{"chunks": [...]}}"""
        # owner 2026-12-04 "mention skandha and adhyay to keep it authentic": the opening names its place in the book
        from services import book_source
        ref = story.get("source_ref") if isinstance(story.get("source_ref"), dict) else {}
        spoken = book_source.spoken_source(ref) if start == 0 else ""
        if spoken:
            sprompt += (f"\n\nSOURCE MENTION (required): in scene 1 or 2 the narrator names where this katha is told — "
                        f"\"{spoken}\" — naturally, in one phrase, with both the skandha and the adhyay.")
        got, best = [], None
        for attempt in range(2):
            data = await ask_json("You write vivid, faithful Hindi narration for mythology videos. JSON only.", sprompt,
                                  session="script-section", retries=1)
            got = [c for c in (data or {}).get("chunks") or [] if isinstance(c, dict)]
            issues = section_issues(got, len(part), earlier)
            if spoken and not any(book_source.mentions_source(c.get("voiceover"), ref) for c in got[:2]):
                issues.append(f"scene 1 or 2 must name the source with skandha and adhyay: \"{spoken}\"")
            print(f"[script] section {start + 1}-{start + len(part)} attempt {attempt + 1}: {len(got)} scenes, "
                  f"{issues or 'ok'}", flush=True)
            # keep the best attempt with the right count: a retry that returned 15 scenes restarted the story and its
            # first 8 replaced a usable section (2026-10-24)
            if len(got) == len(part) and (best is None or len(issues) < best[0]):
                best = (len(issues), got)
            if not issues:
                break
            sprompt += "\n\nYour previous answer broke these rules: " + "; ".join(issues) + ". Write it again."
        got = best[1] if best else got
        if spoken and got and not any(book_source.mentions_source(c.get("voiceover"), ref) for c in got[:2]):
            got[0]["voiceover"] = f"{spoken} की कथा है। " + str(got[0].get("voiceover") or "")  # never left out
        for k, c in enumerate(got[:len(part)]):  # the outline decides beat and cast
            c["beat"], c["cast"] = part[k].get("beat"), [x for x in part[k].get("cast") or [] if x in roster_ids or not roster_ids]
        chunks.extend(got[:len(part)])

    anchor = "; ".join(f"{c.get('name')}: {str(c.get('description') or '')[:300]}" for c in roster or [])
    return {"title_hindi": out.get("title_hindi"), "title_english": out.get("title_english"), "chunks": chunks,
            "characters": roster or [], "character_sheet": {"anchor": anchor},
            "voice": {"language": lang_name, "tone": channel.get("tone")}, "music": {},
            "cta_text": channel.get("cta_text"), "outline": [dict(s) for s in scenes]}
