import json
import os

from services.llm import (ask_json, ask_json_fast, ask_json_reasoning,
                          estimate_llm_cost, pick_creative_model)
from services import render_opts, sfx, shots
from services.pipeline_guard import (normalize_metadata, normalize_qa,
                                     normalize_script)
from services.limits import MAX_SCENES, MAX_SECONDS


# Native script per narration language — a bare code ("hi") made the writer produce romanised Hinglish
# (E2E Dhundhumar 2026-10-20); naming the script fixes it, and voiceover_script_ok() verifies it.
SCRIPTS = {"hi": ("Hindi", "Devanagari (देवनागरी)", "\u0900-\u097f"), "mr": ("Marathi", "Devanagari (देवनागरी)", "\u0900-\u097f"),
           "bn": ("Bengali", "Bengali script (বাংলা)", "\u0980-\u09ff"), "ta": ("Tamil", "Tamil script (தமிழ்)", "\u0b80-\u0bff"),
           "te": ("Telugu", "Telugu script (తెలుగు)", "\u0c00-\u0c7f"), "gu": ("Gujarati", "Gujarati script (ગુજરાતી)", "\u0a80-\u0aff"),
           "kn": ("Kannada", "Kannada script (ಕನ್ನಡ)", "\u0c80-\u0cff"), "ml": ("Malayalam", "Malayalam script (മലയാളം)", "\u0d00-\u0d7f"),
           "pa": ("Punjabi", "Gurmukhi (ਗੁਰਮੁਖੀ)", "\u0a00-\u0a7f"), "ur": ("Urdu", "Urdu (Perso-Arabic) script", "\u0600-\u06ff")}


def narration_language(code: str) -> str:
    code = (code or "hi").lower()
    if code not in SCRIPTS:
        return "English" if code == "en" else code
    name, script, _ = SCRIPTS[code]
    return (f"{name}, written in {script} — never in Latin/Roman letters (no Hinglish transliteration); "
            f"Sanskrit names also in {script.split(' (')[0]}")


def voiceover_script_ok(script: dict, code: str) -> bool:
    """True unless the voiceovers of a non-English script are mostly Latin letters."""
    import re
    if (code or "hi") not in SCRIPTS:
        return True
    text = " ".join(str(c.get("voiceover") or "") for c in (script or {}).get("chunks") or [])
    native = len(re.findall(f"[{SCRIPTS[code or 'hi'][2]}]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return native >= latin


def script_language(story: dict, channel: dict) -> str:
    return ((story.get("render") or {}).get("language") or channel.get("language") or "hi").lower()


def chunk_script_ok(text: str, code: str) -> bool:
    return voiceover_script_ok({"chunks": [{"voiceover": text}]}, code)


async def native_script_voiceovers(chunks: list, code: str) -> tuple:
    """Rewrite narration lines written in Latin letters (romanised Hinglish) into the language's own script, in natural
    spoken language, same meaning and length. Kokoro/XTTS read Latin text with English rules — the Dhundhumar E2E voice
    (2026-10-20) was degraded exactly that way. Returns ({index: new_text}, cost)."""
    bad = [i for i, c in enumerate(chunks) if not chunk_script_ok(str(c.get("voiceover") or ""), code)]
    if not bad or code not in SCRIPTS:
        return {}, 0.0
    name, script, _ = SCRIPTS[code]
    lines = [{"index": i, "text": chunks[i].get("voiceover", "")} for i in bad]
    prompt = (f"These narration lines of a {name} video are written in Latin letters. Rewrite each in natural spoken {name}"
              f" written ONLY in {script} — same meaning, same length (±3 words), proper names in {script.split(' (')[0]}, "
              f"English loan words also in {script.split(' (')[0]}. Keep the order.\n"
              f"{json.dumps(lines, ensure_ascii=False)}\n"
              'Return ONLY JSON: {"lines": [{"index": 0, "text": "..."}]}')
    data = await ask_json(SCRIPT_SYSTEM, prompt, session="native-script")
    out = {}
    for row in data.get("lines") or []:
        try:
            i, t = int(row.get("index")), str(row.get("text") or "").strip()
        except (TypeError, ValueError):
            continue
        if i in bad and t and chunk_script_ok(t, code):
            out[i] = t
    return out, estimate_llm_cost(prompt, json.dumps(data, ensure_ascii=False))


# ── System prompts ────────────────────────────────────────────────────────────

STORY_SYSTEM = (
    "You are an expert story analyst for Indian mythology (Puranas, Bhagwat, Ramayana, Mahabharata), "
    "Panchatantra and folk traditions (Thakurmar Jhuli, Bengali and Hindi folk tales). You find short, "
    "self-contained stories with strong visual and emotional arcs that will work as 60-120 second vertical videos. "
    "You always respond with valid JSON only."
)

# The writer is told what virality v2 (services/virality.py) scores — Gemini scripts scored 55-58 mostly on parts it
# was never asked for: no viewer question / sign-off (engagement 2/10), sentences split across scenes (fragments cap),
# feelings told instead of shown (emotion 5/10), weak payoff (calibration 2026-10-24).
VIRALITY_RUBRIC = """HOW THIS SCRIPT IS SCORED (aim for 85+/100):
- Hook (20): scene 1 opens with a shocking question or moment within 8 seconds and names the famous deity/hero.
- Retention (25): the whole episode in order, no filler; a re-hook about every 6 scenes (a new question, "लेकिन…",
  "तभी अचानक…", a reveal) so viewers keep watching; scenes of 6-10 seconds.
- Emotion & stakes (15): SHOW feelings through dialogue, action and physical detail ("उसकी आवाज़ काँप उठी", a direct line of
  speech) instead of naming them ("he was sad"); make clear who wants what and what is at risk.
- Payoff (10): a genuine reversal the viewer did not expect, and a vivid, satisfying climax and resolution.
- Topic (10): bring out the lesser-known, surprising details of the episode, not only the familiar summary.
- Engagement (10): the last scene asks the viewers one question to answer in the comments (e.g. "आप होते तो क्या करते? कमेंट में
  बताइए") and ends with a devotional sign-off (e.g. "जय श्री कृष्ण"); one or two lessons that touch the viewer's own life.
- Every scene's narration is one or two COMPLETE sentences — never split a sentence or a line of dialogue across scenes
  (each scene is voiced separately). No narration about the screen, camera, narrator or video.
- Titles: curious, with the famous name, under 70 characters."""

SCRIPT_SYSTEM = (
    "You are a viral video scriptwriter for Indian mythology and folk story channels. You master the retention "
    "structure Hook > Story > Twist > Climax > Action > Lesson, and write gripping, emotional, visually vivid "
    "scripts. You always respond with valid JSON only."
)

QA_SYSTEM = (
    "You are a meticulous quality-control analyst for short-form video content. You evaluate scripts against "
    "beat integrity, character/visual consistency, pacing, content safety and retention. You always respond with valid JSON only."
)

METADATA_SYSTEM = (
    "You are a YouTube Shorts / Instagram Reels growth expert for Indian mythology and folk story channels. "
    "You write click-worthy titles, rich descriptions and trending hashtags. You always respond with valid JSON only."
)

EDITOR_SYSTEM = (
    "You are the chief editor and fact-checker of an AI story-video studio for mythology, folk tales and "
    "public-interest news. You verify scripts against source material, correct factual and continuity errors, "
    "strengthen hooks and payoffs, and score viral potential honestly. You always respond with valid JSON only."
)

IMPROVE_SYSTEM = (
    "You are the improvement coach of an AI story-video studio. After a video has been assessed you pinpoint "
    "the single weakest scope and propose minimal, targeted edits that can only raise the overall viral score. "
    "You never invent story facts, never repeat a scope that already failed to improve the score, and prefer "
    "zero edits over churn. You always respond with valid JSON only."
)

SEGMENT_SYSTEM = (
    "You are a video pre-production supervisor. You take a WRITER'S EXISTING script (narration, "
    "dialogue and stage directions) and break it into ~10-second vertical-video scenes WITHOUT "
    "inventing new plot. You preserve the author's narration and dialogue wording faithfully, build "
    "one character-consistency sheet, assign the visible cast per scene, and write vivid English "
    "image/video prompts. You always respond with valid JSON only."
)

CAST_PLAN_SYSTEM = (
    "You plan character rosters for short story videos. Given a story premise you list exactly the "
    "characters physically present in at least one scene — nobody else. You never include the narrator "
    "or characters who are only mentioned in dialogue. You always respond with valid JSON only."
)


# ── Story identification ──────────────────────────────────────────────────────

async def identify_stories(book_title: str, text: str, channel_name: str):
    prompt = f"""Read the following OCR text from the scanned book "{book_title}" and identify ALL self-contained stories suitable for 60-120 second vertical videos for the channel "{channel_name}".

CRITERIA: each story must have a beginning, conflict, resolution and a moral or emotional payoff; must be self-contained; must have visual potential; emotional arc.
Extract for each story:
- title_hindi, title_english (translate if the text is Bengali/English, transliterate names)
- source (book + chapter reference), page_start, page_end (integers, best-effort from the text)
- category: Mythology | Moral | Folk | Ghost
- characters: [{{"name": str, "description": str (concise VISUAL description: age, clothing, build, aura)}}]
- setting, conflict, twist, climax, resolution, moral (one line each)
- emotional_tone (e.g. Devotional, Suspense, Horror, Hope), target_audience: Kids | General
- visual_style (e.g. "Indian miniature painting", "whimsical storybook illustration"), estimated_length: "60s"|"90s"|"120s"

Return JSON: {{"stories": [ ... ]}}. If no suitable story is found return {{"stories": []}}.

OCR TEXT:
{text[:22000]}"""
    data = await ask_json(STORY_SYSTEM, prompt, session="story-id")
    cost = estimate_llm_cost(prompt, json.dumps(data))
    stories = data.get("stories", []) if isinstance(data, dict) else []
    return stories, cost


# ── Cast planning (Phase 1 of script generation) ─────────────────────────────
#
# The pipeline splits script generation into two LLM calls:
#   Phase 1 (plan_cast)     — decide the character roster before any chunks exist.
#   Phase 2 (write_script)  — write scenes with the roster pinned as the ONLY
#                             allowed cast IDs.
# This eliminates the "unknown cast ID at image time" class of failure at the
# source: chunks can only reference IDs the roster has already agreed on.

async def plan_cast(story: dict, channel: dict):
    """Return (roster, cost) — a list of {id, name, description} for every
    character who physically appears in the story. Any seeded characters on
    the story record are passed through so Phase 2 can use them as given."""
    seeded = [c for c in (story.get("characters") or [])
              if isinstance(c, dict) and c.get("name") and c.get("description")]

    story_view = {k: story.get(k) for k in
                  ("title_english", "title_hindi", "category", "setting",
                   "conflict", "twist", "climax", "resolution", "moral",
                   "emotional_tone", "visual_style", "target_audience")
                  if story.get(k)}
    # prompt-created stories carry the whole legend only in source_text — without it the planner sees just the title
    # and invents a one-person cast (E2E Dhundhumar 2026-10-20: Kuvalashva, Dhundhu, Uttanka all missing)
    if story.get("source_text"):
        story_view["source"] = str(story["source_text"])[:4000]

    seed_block = ""
    if seeded:
        seed_block = (
            "\n\nALREADY ESTABLISHED (keep these entries exactly as given — same id, "
            "same name, same description — and include them in your output):\n"
            + json.dumps(seeded, ensure_ascii=False, indent=2)
        )

    prompt = f"""List every character who appears PHYSICALLY in this story.

Story:
{json.dumps(story_view, ensure_ascii=False, indent=2)}
{seed_block}

Rules:
- Include only people visible in at least one scene (and an animal that plays a role, e.g. a talking mongoose).
- Do NOT include the narrator, off-screen voices, or people merely mentioned in dialogue.
- Include the antagonist and any supporting characters who share a scene, and a disguised god or guest as his own entry.
- ONE ENTRY PER INDIVIDUAL — never a group: "a Brahmin family" becomes the Brahmin, his wife, his son and his
  daughter-in-law, each with an own id; "the Pandavas" become five entries; a crowd is not a character.
- Each "id" is a short lowercase identifier (letters, digits, underscores) unique within the list.
- Each "description" makes the character VISUALLY UNMISTAKABLE from every other character in this list: gender and age
  in years, skin tone, face (beard / moustache / clean-shaven, eyes, distinguishing marks), hair (colour, length,
  style), build, and a costume COLOUR PALETTE that no other character shares, plus one signature accessory. Two
  elderly sages must still differ clearly (e.g. one bald with a short grey beard in ochre, the other with matted
  black-grey hair, long white beard and a deer-skin wrap).
{{nudge}}
Return ONLY JSON: {{"characters": [{{"id": "...", "name": "...", "description": "..."}}]}}"""

    data = await _plan_cast_call(story, prompt.replace("{nudge}", ""))
    cost = estimate_llm_cost(prompt, json.dumps(data, ensure_ascii=False))
    roster = [c for c in (data.get("characters") or [])
              if isinstance(c, dict)
              and isinstance(c.get("id"), str) and c["id"].strip()
              and isinstance(c.get("name"), str) and c["name"].strip()
              and isinstance(c.get("description"), str) and c["description"].strip()]
    if not roster:
        roster = seeded
    problems = cast_issues(roster)
    if problems:  # one corrective round with the problems named
        print(f"[script] cast plan problems: {problems}", flush=True)
        data2 = await _plan_cast_call(story, prompt.replace(
            "{nudge}", "PREVIOUS ATTEMPT WAS REJECTED: " + "; ".join(problems) + ". Fix exactly these points.\n"))
        roster2 = [c for c in (data2.get("characters") or []) if isinstance(c, dict) and str(c.get("id") or "").strip()
                   and str(c.get("name") or "").strip() and str(c.get("description") or "").strip()]
        if roster2 and len(cast_issues(roster2)) < len(problems):
            roster = roster2
    return roster, cost


async def _plan_cast_call(story: dict, prompt: str) -> dict:
    """Cast planning needs judgment: the director's model; local only for short user stories (a local fast model gave
    look-alike sages and a one-entry 'Brahmin family', 2026-10-22)."""
    from services import director
    long_or_auto = int(story.get("target_seconds") or 90) >= 150 or story.get("autopilot")
    try:
        return await director.ask(prompt, system=CAST_PLAN_SYSTEM, local_session="plan-cast", require_cloud=bool(long_or_auto))
    except director.CloudUnavailable:
        raise
    except Exception:
        return await ask_json(CAST_PLAN_SYSTEM, prompt, session="plan-cast", fast=True)


def cast_issues(roster: list) -> list:
    """Deterministic distinctness check of a planned cast."""
    import difflib
    import re
    from services import scene_direction
    out = []
    for c in roster:
        if scene_direction.is_group(c):
            out.append(f"'{c.get('name')}' is a group — list each member as an individual")
        d = str(c.get("description") or "").lower()
        if not scene_direction.is_animal(c) and not re.search(r"\b(man|woman|boy|girl|male|female|king|queen|prince|"
                                                              r"princess|god|goddess|sage|he|she|his|her|demon)\b", d):
            out.append(f"'{c.get('name')}' has no gender")
        if not scene_direction.is_animal(c) and not re.search(r"\d|young|old|elderly|middle-aged|child|teen|aged|youth", d):
            out.append(f"'{c.get('name')}' has no age")
    strip = lambda c: re.sub(re.escape(str(c.get("name") or "")), "", str(c.get("description") or ""), flags=re.I).lower()
    for i, a in enumerate(roster):
        for b in roster[i + 1:]:
            if difflib.SequenceMatcher(None, strip(a), strip(b)).ratio() > 0.6:
                out.append(f"'{a.get('name')}' and '{b.get('name')}' are described almost identically — make them clearly different")
    return out[:8]


# ── Script writing (Phase 2 of script generation) ────────────────────────────

async def write_script(story: dict, channel: dict, target_seconds: int = 90,
                       roster: list = None, reject_ids: list = None,
                       quality_nudge: dict = None, preserve_scenes: int = 0):
    """Write the retention script. If `roster` is given, every cast ID in every
    chunk MUST be one of the roster's ids — the prompt says so explicitly, and
    llm._SCRIPT_SCHEMA enforces the array-of-strings shape at the sampler level.
    `reject_ids` names IDs that a previous attempt emitted but that were not in
    the roster; the model is told to avoid them this time."""
    target_seconds = max(30, min(MAX_SECONDS, int(target_seconds or 90)))
    # If the source text has explicit scene headers, one chunk per scene —
    # do not compress. Otherwise aim for the target duration.
    if preserve_scenes and preserve_scenes >= 3:
        n_chunks = min(preserve_scenes, MAX_SCENES)
    else:
        n_chunks = max(3, round(target_seconds / 10))
    kids = channel.get("is_kids")
    lang = script_language(story, channel)
    story_view = {k: v for k, v in story.items()
                  if k not in ("source_text", "script", "media")}
    source = (story.get("source_text") or "").strip()
    source_block = (
        f"\n\nSOURCE SCRIPT/PROMPT (user-provided — follow this content faithfully):\n{source[:12000]}"
        if source else ""
    )

    roster = roster or []
    roster_ids = [c.get("id") for c in roster
                  if isinstance(c, dict) and isinstance(c.get("id"), str) and c["id"].strip()]
    roster_block = ""
    if roster_ids:
        roster_block = (
            "\n\nCHARACTER ROSTER (FIXED — every cast ID in every chunk MUST be one of these):\n"
            + json.dumps(roster, ensure_ascii=False, indent=2)
            + "\nAllowed cast IDs: " + ", ".join(f'"{i}"' for i in roster_ids)
            + "\nUse these exact IDs in every chunk's \"cast\" array. Do NOT invent "
              "new IDs. If a scene genuinely needs a character who is not listed, "
              "add them to the top-level \"characters\" array with a matching id — "
              "but prefer sticking to the roster."
        )

    nudge_block = ""
    if quality_nudge:
        lines = ["\n\nPREVIOUS ATTEMPT HAD THESE PROBLEMS — this attempt must not:"]
        if "duplicate_voiceovers" in quality_nudge:
            lines.append(
                "- Voiceovers were repeated verbatim across chunks. "
                "EVERY chunk must have a DISTINCT voiceover. Do not reuse a line. "
                "Each chunk advances the story; if you cannot think of new text for "
                "a chunk, DELETE that chunk rather than duplicate."
            )
        if "offensive_terms" in quality_nudge:
            lines.append("- The narration used a caste slur or derogatory community word. Rewrite those lines respectfully; "
                         "never use caste names as insults.")
        if "narration_too_short" in quality_nudge:
            est, tgt, words = quality_nudge["narration_too_short"]
            lines.append(f"- The narration was only {words} words (about {est} s spoken) for a {tgt} s video. Write about "
                         f"{int(tgt * 2.4)} words in total: each scene 20-30 words (one or two full sentences), and tell "
                         "MORE of the story — more events, dialogue and detail, not more lessons.")
        if "sermon_padding" in quality_nudge:
            lines.append(f"- {len(quality_nudge['sermon_padding'])} scenes preached (\"this story teaches us…\", \"remember…\"). "
                         "Only the final lesson scene and the call to follow may do that; every other scene must SHOW an "
                         "event of the story. Use the extra scenes for more story (authentic episodes of this legend).")
        if "fragments" in quality_nudge:
            lines.append("- Some scenes were unfinished sentences or under four words. Every scene's narration must be one or "
                         "two complete sentences (15-30 words).")
        if "repetitive_visuals" in quality_nudge:
            lines.append("- The video_prompts were near-identical character portraits. Rewrite EVERY video_prompt as the "
                         "specific event of its scene (action, other characters, setting, moment); no two alike.")
        if "too_many_lessons" in quality_nudge:
            lines.append(f"- {quality_nudge['too_many_lessons']} chunks were lesson/CTA. Use 1-2 lesson chunks at the end; "
                         "spend the other chunks on the story's events, conflict and climax.")
        if "no_lesson" in quality_nudge:
            lines.append("- No lesson was delivered. End with 1-2 lesson chunks that state one or two clear lessons from the story.")
        if "wrong_script" in quality_nudge:
            lines.append(f"- Voiceovers were written in Latin letters. Write EVERY voiceover in {narration_language(lang)}.")
        if "chunk_count_out_of_range" in quality_nudge:
            actual, lo, hi = quality_nudge["chunk_count_out_of_range"]
            lines.append(
                f"- You produced {actual} chunks. You MUST produce between "
                f"{lo} and {hi} chunks. Count them before responding."
            )
        if "missing_beats" in quality_nudge:
            lines.append(
                f"- These beats were missing: "
                f"{', '.join(quality_nudge['missing_beats'])}. "
                f"Every beat must appear at least once."
            )
        nudge_block = "\n".join(lines)

    reject_block = ""
    if reject_ids:
        reject_block = (
            "\n\nPREVIOUS ATTEMPT REJECTED. Your last output used these cast IDs that "
            "were not in the allowed roster: " + ", ".join(f'"{i}"' for i in reject_ids) +
            ". This attempt MUST use only the allowed IDs listed above."
        )

    prompt = f"""Create a ~{target_seconds} second vertical video script for this story, for the channel "{channel.get('name')}".

CHANNEL DIRECTION:
- Narration language: {narration_language(lang)}
- Tone: {channel.get('tone')}
- Safety: {"STRICT for kids (7+): no gore, no terrifying imagery, ghosts must be playful/gentle, moral must be kind" if kids else "General audience 13+: tension and mild darkness allowed, no explicit content"}
- Visual style: {render_opts.art_style(story, channel)}
- CTA: {channel.get('cta_text')}
{source_block}
STORY JSON:
{json.dumps(story_view, ensure_ascii=False, default=str)}
{roster_block}{reject_block}{nudge_block}

{VIRALITY_RUBRIC}

REQUIREMENTS:
- EXACTLY {n_chunks} chunks of ~10 seconds each (total ≈ {target_seconds}s; may run ±15%).
- Across the chunks, cover ALL SIX beats in order: hook (first chunk), story, twist, climax, action, lesson. The story beats get almost all chunks (a long video tells the WHOLE episode in rich detail: setting, characters' motives, rising conflict, turns, climax, aftermath). End with 1-2 "lesson" chunks (the last ones) delivering one or two DISTINCT, clear lessons drawn from the story; the final chunk ends with the CTA woven naturally. Hook is only chunk 1.
- NEVER repeat a line, a sentence, or the same idea in other words: every chunk must say something new and move the story forward.
- Each chunk:
    "beat" (hook|story|twist|climax|action|lesson),
    "voiceover" (max 28 words, spoken word for word; chunk 1 must be an irresistible question or shocking line),
    "visual" (one-line scene summary),
    "video_prompt" (DETAILED English prompt for AI image generation of THIS scene's EVENT: who does what to whom, where, in which moment — the action the narration describes (a demon rising from the sand breathing fire, a prince drawing his bow, a sage pleading before a throne); name the visible characters by name but do NOT re-describe their faces or costumes (the character bible does that); the setting and lighting; 9:16 vertical. Every scene's video_prompt must be clearly DIFFERENT — never a character portrait, never "X standing in front of a landscape". Stage it like a film frame: who is where (left/right, foreground/background), each figure's pose and gesture, who looks at whom, what they physically do — never all characters standing in a row facing the camera. When the narration involves the antagonist (fight, defeat, threat), the antagonist must be visible and in "cast".),
    {shots.prompt_menu()},
    {sfx.prompt_menu()},
    "emotion",
    "music_mood" (devotional|suspense|horror|moral|action|sad|happy),
    "cast" (array of character IDs who are PHYSICALLY VISIBLE in this scene — use exact IDs from the roster above, or an empty array [] for environment-only scenes).
- "character_sheet": {{"anchor": a single dense paragraph describing EVERY recurring character's exact appearance (age, face, hair, clothing colors, build, accessories) plus the global art style and color palette — this anchor will be reused verbatim for every generated image to keep characters identical across segments.}}
- "characters": [{{"id": "<short lowercase identifier>", "name": "<display name>", "description": "<dense VISUAL description>"}}] — one entry per recurring character who appears in any chunk's "cast". If the roster above is provided, mirror it here (same ids).
- "voice": {{"language", "tone"}}, "music": {{"instruments": [..]}}, "cta_text".

Return ONLY valid JSON."""

    if target_seconds >= 150:
        # long-form (3-4 min, ~21 scenes): the director's model writes faster and better Hindi than the local 14B on
        # CPU, whose output cap would cut a 21-scene script mid-way; local stays the fallback (director.ask)
        from services import director
        try:
            # the cloud model writes it in one reply; locally a one-reply long script collapsed (story told in 11 of
            # 32 scenes, then filler and a second climax — 2026-10-24), so the local path writes it in checked stages
            data = await director.ask(prompt, system=SCRIPT_SYSTEM, local_session="script", require_cloud=True,
                                      local=os.environ.get("SF_STAGED_SCRIPT", "1") == "0")
        except director.CloudUnavailable:
            if os.environ.get("SF_STAGED_SCRIPT", "1") == "0" or not director._local_creative_ok(None):
                raise
            from services import script_staged
            data = await script_staged.write(story, channel, target_seconds, roster, narration_language(lang),
                                             nudge=nudge_block + "\n\n" + VIRALITY_RUBRIC)
    else:
        data = await ask_json(SCRIPT_SYSTEM, prompt, session="script")
    data = normalize_script(data, story)
    cost = estimate_llm_cost(prompt, json.dumps(data, ensure_ascii=False))
    return data, cost


# ── Segment an existing script (LLM, CPU) ─────────────────────────────────────

async def segment_script(story: dict, channel: dict, target_seconds: int = 90,
                        preserve_scenes: int = 0):
    target_seconds = max(30, min(MAX_SECONDS, int(target_seconds or 90)))
    n_chunks = max(3, round(target_seconds / 10))
    lang = channel.get("language", "hi")

    # Hard preservation directive when the source has scene headers.
    if preserve_scenes and preserve_scenes >= 3:
        scene_rules = (
            f"The source script has EXACTLY {preserve_scenes} scene headers "
            f"(SHOT 1, SHOT 2, ... or Scene 1, Scene 2, ...). "
            f"Produce EXACTLY {preserve_scenes} chunks, one per scene header, "
            "in the same order as the source.\n"
            "- DO NOT merge adjacent scenes, even if one is short.\n"
            "- DO NOT drop a scene. If narration is sparse, still emit a chunk "
            "with whatever voiceover and visual the source provides.\n"
            "- DO NOT invent scenes that are not in the source.\n"
            "- Each chunk's 'voiceover' must come from that scene's NARRATOR "
            "or dialogue block. Do not paraphrase; copy the source wording.\n"
            "- Each chunk's 'visual' must come from that scene's VISUAL block.\n"
            "- If a scene has no voiceover, use an empty string — the pipeline "
            "will fill it in later."
        )
    else:
        scene_rules = (
            f"Aim for about {n_chunks} scenes of ~10 seconds each (may run "
            "+15%). You may merge tiny passages or split long ones."
        )

    source = (story.get("source_text") or "").strip()
    if not source:
        raise ValueError("no script text to segment")
    prompt = f"""Segment the EXISTING script below into a shot list for a ~{target_seconds}s vertical video on channel "{channel.get('name')}".

DO NOT invent a new story or change the plot. Preserve the author's narration/dialogue
wording faithfully (translate into {lang} ONLY if it is not already in that language).

{scene_rules}

Return ONLY valid JSON:
{{
  "title": "<short title taken from the script>",
  "characters": [{{"id": "<lowercase identifier>", "name": "<name>", "description": "<dense VISUAL description: age, face, hair, clothing colors, build, accessories>"}}],
  "character_sheet": {{"anchor": "<ONE dense paragraph describing EVERY recurring character's exact appearance PLUS the global art style and color palette — reused verbatim for every generated image so characters stay identical>"}},
  "chunks": [
    {{
      "beat": "hook|story|twist|climax|action|lesson",
      "voiceover": "<the spoken narration/dialogue for this scene, in {lang}, max ~28 words, taken faithfully from the script>",
      "visual": "<one-line scene summary>",
      "video_prompt": "<DETAILED English prompt for AI image/video: subject, action, setting, lighting, mood; 9:16 vertical; no text; no watermark>",
      "shot": "{'|'.join(shots.SHOTS)}",
      "camera": "{'|'.join(shots.CAMERAS)}",
      "sfx": ["<0-2 of {'|'.join(sfx.TAGS)}>"],
      "emotion": "<emotion>",
      "music_mood": "devotional|suspense|horror|moral|action|sad|happy",
      "cast": ["<exact id from the characters list who is PHYSICALLY VISIBLE in this scene>"]
    }}
  ]
}}

RULES:
- Chunk 1 beat = hook. The last chunk beat = lesson and weaves the CTA "{channel.get('cta_text', '')}" in naturally.
- "cast" lists ONLY people physically visible in the frame (empty array [] for environment-only scenes). Use the SAME ids as in "characters".
- Visual style for every prompt: {render_opts.art_style(story, channel)}
- Safety: {"STRICT for kids (7+): gentle, no gore or terror" if channel.get('is_kids') else "General audience 13+"}

SCRIPT:
{source[:16000]}"""
    model = pick_creative_model()
    data = await ask_json(SEGMENT_SYSTEM, prompt, session="segment-script", model=model)
    data = normalize_script(data, story)
    cost = estimate_llm_cost(prompt, json.dumps(data, ensure_ascii=False))
    if not isinstance(data, dict) or not isinstance(data.get("chunks"), list) or not data["chunks"]:
        raise ValueError("script segmentation returned no scenes")
    return data, cost


async def regenerate_chunk(story: dict, channel: dict, index: int):
    chunks = (story.get("script") or {}).get("chunks") or []
    if index < 0 or index >= len(chunks):
        raise ValueError("invalid segment index")
    current = chunks[index]
    previous = chunks[index - 1] if index > 0 else {}
    following = chunks[index + 1] if index + 1 < len(chunks) else {}
    prompt = f"""Rewrite only segment {index + 1} of this short vertical video script.

Keep the story facts, beat ({current.get('beat', 'story')}), language, recurring characters, and continuity intact.
Make the narration natural to speak in about 8-12 seconds. Make the visual reveal a specific cinematic moment rather than repeating the narration.
Return ONLY JSON with exactly these string fields: voiceover, visual, video_prompt, cast (array of visible character IDs for this scene — empty array [] for environment-only).
The video_prompt must be a detailed English prompt for a high-quality 9:16 image/video frame: clear subject, action, setting, lighting, mood, anatomy, composition, no text, no watermark.

CHANNEL: {json.dumps({k: channel.get(k) for k in ('name', 'language', 'tone', 'is_kids')}, ensure_ascii=False)}
CHARACTER SHEET: {(story.get('character_sheet') or {}).get('anchor', '')[:1800]}
PREVIOUS SEGMENT: {json.dumps(previous, ensure_ascii=False, default=str)}
CURRENT SEGMENT: {json.dumps(current, ensure_ascii=False, default=str)}
NEXT SEGMENT: {json.dumps(following, ensure_ascii=False, default=str)}"""
    data = await ask_json(SCRIPT_SYSTEM, prompt, session=f"segment-script-{index}")
    if isinstance(data, dict) and "cast" in data:
        from services.pipeline_guard import as_string_list
        data["cast"] = as_string_list(data.get("cast"))
    cost = estimate_llm_cost(prompt, json.dumps(data, ensure_ascii=False))
    if not isinstance(data, dict) or not data.get("voiceover") or not data.get("video_prompt"):
        raise ValueError("segment rewrite returned incomplete data")
    return data, cost


# ── Review edits ──────────────────────────────────────────────────────────────

async def apply_review_edits(story: dict, channel: dict, notes: str):
    prompt = f"""Apply the reviewer's requested edits to this short vertical video script.

Reviewer notes:
{notes[:4000]}

Return ONLY JSON with:
- edits: a list of at most 6 objects, each with index (integer) and any changed string fields among voiceover, visual, video_prompt, camera ({'|'.join(shots.CAMERAS)}), shot ({'|'.join(shots.SHOTS)}), sfx (array of {'|'.join(sfx.TAGS)}), emotion, cast (array of visible character IDs for that scene)
- summary: one short sentence describing what was changed

Only edit the segments needed by the notes. Preserve source facts, recurring-character continuity, the beat order, and the channel language. Keep video_prompt detailed, cinematic, English, vertical 9:16, with no text or watermark.

CHANNEL: {json.dumps({k: channel.get(k) for k in ('name', 'language', 'tone', 'is_kids')}, ensure_ascii=False)}
CHARACTER SHEET: {(story.get('character_sheet') or {}).get('anchor', '')[:1800]}
SCRIPT: {json.dumps(story.get('script') or {}, ensure_ascii=False, default=str)}"""
    data = await ask_json_reasoning(EDITOR_SYSTEM, prompt, session="review-edits")
    cost = estimate_llm_cost(prompt, json.dumps(data, ensure_ascii=False))
    if not isinstance(data, dict) or not isinstance(data.get("edits"), list):
        raise ValueError("review edit response was incomplete")
    return data, cost


# ── QA ────────────────────────────────────────────────────────────────────────

async def run_qa(story: dict, channel: dict):
    prompt = """QA-check this short-video script. Evaluate:
1. beats_present — all six beats hook/story/twist/climax/action/lesson appear across chunks (check the "beat" fields AND narrative content)
2. character_consistency — visual prompts + character sheet keep recurring characters/places visually identical; cast lists match image prompts
3. pacing — about {n_target} scenes for a {secs}-second video, no voiceover over ~32 words (a scene would overrun ~10s), hook lands in first 5s
4. content_safety — vs channel safety level "{safety}"{kids}
5. hook_strength — rate 0-10 (>7 to pass)
6. retention_prediction — predicted avg view duration percent 0-100 (>60 to pass)

Return JSON (score on a 0-10 scale, NOT 0-100): {{"passed": bool, "score": 0-10, "checks": [{{"name": str, "passed": bool, "detail": str}}], "issues": [str], "suggestions": [str]}}

CHANNEL: {ch}
SCRIPT: {script}"""
    secs = int(story.get("target_seconds") or 90)
    prompt = prompt.format(
        n_target=max(3, round(secs / 10)), secs=secs,
        safety=channel.get("safety_level"),
        kids=" — age-appropriate for children, playful not terrifying" if channel.get("is_kids") else "",
        ch=json.dumps({k: channel.get(k) for k in ("name", "tone", "is_kids", "safety_level")},
                      ensure_ascii=False, default=str),
        script=json.dumps(story.get("script", {}), ensure_ascii=False, default=str),
    )
    data = await ask_json_reasoning(QA_SYSTEM, prompt, session="qa")
    data = normalize_qa(data)
    cost = estimate_llm_cost(prompt, json.dumps(data))
    return data, cost


# ── Metadata ──────────────────────────────────────────────────────────────────

async def make_metadata(story: dict, channel: dict):
    prompt = f"""Generate viral publishing metadata for a 60-120s YouTube Shorts / Instagram Reels video.

Story: {json.dumps({k: story.get(k) for k in ("title_hindi", "title_english", "moral", "category", "emotional_tone")}, ensure_ascii=False, default=str)}
Script hook: {story.get('script', {}).get('chunks', [{}])[0].get('voiceover', '')}
Channel: {channel.get('name')}

Return JSON: {{"title": str (<=95 chars, curiosity gap, Hinglish welcome), "description": str (2-3 lines + moral + call to action), "hashtags": [str] (12-18 relevant, mix broad + niche, no # symbol), "thumbnail_text": str (<=5 punchy words for the thumbnail, matching narration language or English)}}"""
    data = await ask_json_fast(METADATA_SYSTEM, prompt, session="meta")
    data = normalize_metadata(data, story, channel)
    cost = estimate_llm_cost(prompt, json.dumps(data))
    return data, cost


# ── Editor pass ───────────────────────────────────────────────────────────────

def _indexed_scenes(story: dict) -> str:
    """The scenes with explicit indexes (an unindexed 37-item list made the editor count positions — with a truncated
    context it returned the last 15 lines as 'corrections' for scenes 1-15 and the video told its ending twice,
    2026-10-22)."""
    keep = ("beat", "voiceover", "visual", "cast")
    return "\n".join(json.dumps({"index": i, **{k: c.get(k) for k in keep}}, ensure_ascii=False, default=str)
                     for i, c in enumerate((story.get("script") or {}).get("chunks") or []))

async def editor_pass(story: dict, channel: dict, source_text: str):
    prompt = f"""Review this short-video script against the SOURCE TEXT below.

SOURCE TEXT (trust this over the script when they conflict):
{source_text[:14000]}

SCRIPT SCENES (in order; "index" is the scene number to use in corrections):
{_indexed_scenes(story)}

CHANNEL: {json.dumps({k: channel.get(k) for k in ("name", "language", "is_kids", "safety_level")}, ensure_ascii=False, default=str)}

TASKS:
1. REPETITION CHECK (do this FIRST, it is a hard error) — read every voiceover in order. If ANY two chunks have the same or near-identical voiceover, or if two consecutive chunks both recycle a phrase, you MUST return a correction for the later one with a genuinely different line that advances the story. Repetition is the single worst failure mode for retention. Do not accept "similar enough" — each chunk's voiceover must be distinct in wording and content.
2. FACT CHECK — verify every event, character, object and their order against the source (who did what to whom; e.g. WHO received/ate/gave the fruit, WHO gave birth to whom). List every segment whose voiceover or visuals need correction. Correct the script to MATCH THE SOURCE, never the other way around.
3. BEAT COVERAGE — every beat in {{hook, story, twist, climax, action, lesson}} must appear in the chunk "beat" fields. If any is missing, correct chunk beats or merge/split chunks so all six are present. The twist must be a genuine reversal; the lesson must pay off emotionally.
4. EDITORIAL PASS — make the hook (segment 0) an irresistible information gap in the narration language; ensure visual prompts REVEAL information instead of repeating the narration word-for-word. Do not invent facts.
5. VIRAL SCORE (0-100, weighted): concept 20, curiosity 15, emotion 15, novelty 10, thumbnail 10, title 10, hook 10, retention structure 5, shareability 5.

Return ONLY valid JSON:
{{"factual_ok": bool,
 "corrections": [{{"index": int, "voiceover": str, "visual": str, "video_prompt": str, "reason": str}}],
 "hook_line": str (improved voiceover for segment 0, or "" if already strong),
 "silence_before_index": int (segment index AFTER which 0.6s dramatic silence plays; -1 if none),
 "viral_score": {{"total": int, "concept": int, "curiosity": int, "emotion": int, "novelty": int, "thumbnail": int, "title": int, "hook": int, "structure": int, "shareability": int, "verdict": str (one line: reject <60 | weak 60-70 | interesting 70-80 | strong 80-90 | produce first 90+)}},
 "editor_notes": [str] (max 5 short human-readable notes)}}"""
    data = await ask_json_reasoning(EDITOR_SYSTEM, prompt, session="editor")
    cost = estimate_llm_cost(prompt, json.dumps(data))
    return data, cost


# ── Improvement pass ──────────────────────────────────────────────────────────

async def improvement_pass(story: dict, channel: dict, history: list):
    prompt = f"""A short video was produced and assessed by the editor. Pinpoint the EXACT scope of improvement and propose minimal targeted edits that raise the overall viral score.

CURRENT SCORE BREAKDOWN:
{json.dumps(story.get('script', {}).get('viral_score', {}), ensure_ascii=False, default=str)}

EDITOR NOTES FROM ASSESSMENT:
{json.dumps(story.get('script', {}).get('editor', {}), ensure_ascii=False, default=str)}

PREVIOUS IMPROVEMENT ROUNDS (do not repeat these scopes; rounds marked accepted=false did NOT improve the score):
{json.dumps(history, ensure_ascii=False, default=str)}

SCRIPT SCENES (in order; "index" is the scene number to use in edits):
{_indexed_scenes(story)}

CHANNEL: {json.dumps({k: channel.get(k) for k in ("name", "language", "tone", "is_kids")}, ensure_ascii=False, default=str)}

RULES:
- Pick ONE weakest scope: hook | twist setup | emotional stakes | visual reveal | pacing | lesson payoff | title-thumbnail curiosity.
- Edits for at most 3 chunks (plus optionally a new hook_line for chunk 0). Keep every edit factually identical to the source story — never invent events.
- If the script is already strong, return zero edits rather than churn.

Return ONLY valid JSON:
{{"scope": str, "why": str (one line), "edits": [{{"index": int, "voiceover": str, "visual": str, "video_prompt": str, "reason": str}}], "hook_line": str (improved chunk-0 voiceover, or "" if already strong), "expected_gain": int}}"""
    data = await ask_json_reasoning(IMPROVE_SYSTEM, prompt, session="improve")
    cost = estimate_llm_cost(prompt, json.dumps(data))
    return data, cost

# ── Language versions & variants ──────────────────────────────────────────────

TRANSLATE_SYSTEM = (
    "You are a professional dubbing writer for Indian story videos. You translate narration so it sounds natural "
    "when spoken aloud by a native narrator, keeping meaning, names, emotion and roughly the same spoken length. "
    "You always respond with valid JSON only."
)


async def translate_script(story: dict, language_name: str):
    """Translated voiceover per scene + title, same scene count. Visual prompts stay as they are (visuals are reused)."""
    chunks = (story.get("script") or {}).get("chunks") or []
    scenes = [{"index": i, "voiceover": c.get("voiceover", "")} for i, c in enumerate(chunks)]
    prompt = f"""Translate this video narration into {language_name}, written in its native script.
Rules: one translation per scene, same order and count ({len(scenes)}); natural spoken {language_name}, not literal;
keep character and place names (transliterated); keep each line about as long to speak as the original.
Return ONLY JSON: {{"title": "<title in {language_name}>", "scenes": [{{"index": 0, "voiceover": "..."}}]}}

TITLE: {story.get('title_english') or story.get('title_hindi', '')}
SCENES: {json.dumps(scenes, ensure_ascii=False)}"""
    data = await ask_json(TRANSLATE_SYSTEM, prompt, session="translate")
    out = {}
    for s in (data or {}).get("scenes") or []:
        try:
            i = int(s.get("index"))
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(chunks) and str(s.get("voiceover") or "").strip():
            out[i] = str(s["voiceover"]).strip()[:2000]
    missing = [i for i in range(len(chunks)) if i not in out]
    if missing:
        raise ValueError(f"translation incomplete: scenes {', '.join(str(i + 1) for i in missing[:8])} missing")
    cost = estimate_llm_cost(prompt, json.dumps(data, ensure_ascii=False))
    return {"title": str((data or {}).get("title") or "").strip()[:150], "voiceovers": [out[i] for i in range(len(chunks))]}, cost


VARIANTS_SYSTEM = (
    "You are a YouTube Shorts retention expert. You write scroll-stopping opening lines and short thumbnail "
    "texts for Indian story videos, in the video's own language. You always respond with valid JSON only."
)


async def make_variants(story: dict, channel: dict):
    """3 alternative opening (hook) narrations + 3 thumbnail texts."""
    chunks = (story.get("script") or {}).get("chunks") or []
    first = chunks[0].get("voiceover", "") if chunks else ""
    gist = " ".join(c.get("voiceover", "") for c in chunks[:6])[:1500]
    prompt = f"""Story so far (first scenes): {gist}
Current opening line: {first}
Channel: {json.dumps({k: channel.get(k) for k in ('name', 'language', 'tone', 'is_kids')}, ensure_ascii=False)}

Write 3 DIFFERENT alternative opening lines. Each one is a COMPLETE spoken sentence or two of 12-25 words, in the same
language and script as the current opening line, that a narrator reads in the first 4-6 seconds. Use a different hook
technique for each: a question, a surprising fact from THIS story, or starting in the middle of the action. Never end
with "..." and never leave a line unfinished. Also write 3 thumbnail texts (3-5 words, same language).
Do not invent facts that contradict the story.
Return ONLY JSON: {{"hooks": [{{"text": "<full opening line>", "technique": "question"}}], "thumbnails": ["...", "...", "..."]}}"""
    data = await ask_json_reasoning(VARIANTS_SYSTEM, prompt, session="variants")
    def complete(t: str) -> bool:  # local models sometimes return teaser stubs ("क्या आप जानते हैं...")
        return len(t.split()) >= 7 and not t.rstrip().endswith(("...", "…"))

    hooks = [{"text": str(h.get("text")).strip()[:600], "technique": str(h.get("technique") or "")[:30]}
             for h in (data or {}).get("hooks") or [] if isinstance(h, dict) and complete(str(h.get("text") or ""))][:3]
    thumbs = [str(t).strip()[:60] for t in (data or {}).get("thumbnails") or [] if str(t).strip()][:3]
    if not hooks and not thumbs:
        raise ValueError("no variants returned")
    return {"hooks": hooks, "thumbnails": thumbs}, estimate_llm_cost(prompt, json.dumps(data, ensure_ascii=False))


# ── Targeted scene rewrite ────────────────────────────────────────────────────

REWRITE_SYSTEM = ("You are the head writer of a Hindi mythology video channel. You rewrite only the scenes you are given, "
                  "so they continue the story naturally, faithful to the scriptures, in vivid spoken Hindi (Devanagari). "
                  "You always respond with valid JSON only.")


async def rewrite_scenes(story: dict, start: int, end: int, instruction: str) -> list:
    """New chunks for scenes start..end (0-based, inclusive): the same number of scenes, telling story (never preaching),
    with the scenes before and after as context. Used to correct only the defective part of a script (owner
    2026-10-22). Returns [{voiceover, visual, video_prompt, cast, beat}] or raises."""
    from services import director
    chunks = (story.get("script") or {}).get("chunks") or []
    n = end - start + 1
    roster = [{"id": c.get("id"), "name": c.get("name")} for c in story.get("characters") or []]
    before = "\n".join(f"{i + 1}. {c.get('voiceover', '')}" for i, c in enumerate(chunks[:start]))
    after = "\n".join(f"{i + 1}. {c.get('voiceover', '')}" for i, c in enumerate(chunks[end + 1:], start=end + 1))
    prompt = f"""STORY SOURCE:
{str(story.get('source_text') or '')[:3000]}

CHARACTERS (use only these ids in "cast"): {json.dumps(roster, ensure_ascii=False)}

SCENES BEFORE (keep as they are):
{before or '(none)'}

SCENES AFTER (keep as they are):
{after or '(none)'}

TASK: write exactly {n} new scenes to replace scenes {start + 1}-{end + 1}. {instruction}
Rules: each voiceover 15-30 words of natural spoken Hindi in Devanagari; every scene shows ONE new visible event and
moves the story forward; never repeat or paraphrase a line from the scenes before or after; no moralising, no lessons,
no "this story teaches us", no calls to follow — the scenes after already contain the lesson and the call to action.
Return ONLY JSON: {{"scenes": [{{"voiceover": "", "visual": "English description of the image", "cast": ["character ids visible"], "beat": "story|twist|climax|action"}}]}}"""
    data = await director.ask(prompt, system=REWRITE_SYSTEM, local_session="rewrite", require_cloud=True)
    if isinstance(data, list):
        data = {"scenes": data}
    raw = data.get("scenes") or next((v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], dict)), [])
    scenes = [s for s in raw if isinstance(s, dict) and str(s.get("voiceover") or s.get("narration") or "").strip()]
    for s in scenes:
        s["voiceover"] = str(s.get("voiceover") or s.get("narration") or "").strip()
    if len(scenes) != n:
        print(f"[rewrite] reply keys {list(data)[:8]}, {len(scenes)} usable scenes: {json.dumps(data, ensure_ascii=False)[:400]}", flush=True)
    if len(scenes) != n:
        raise ValueError(f"rewrite returned {len(scenes)} scenes, expected {n}")
    ids = {c.get("id") for c in story.get("characters") or []}
    for s in scenes:
        s["cast"] = [c for c in s.get("cast") or [] if c in ids][:4]
        s["video_prompt"] = str(s.get("visual") or "")
        s["beat"] = s.get("beat") if s.get("beat") in ("story", "twist", "climax", "action") else "story"
    return scenes


# ── Storyline flow check ─────────────────────────────────────────────────────

FLOW_SCHEMA = {"type": "object", "required": ["ok", "problems"], "properties": {
    "ok": {"type": "boolean"},
    "problems": {"type": "array", "items": {"type": "object", "required": ["type", "scenes", "detail"], "properties": {
        "type": {"type": "string"}, "scenes": {"type": "array", "items": {"type": "integer"}}, "detail": {"type": "string"}}}}}}


async def story_flow_check(story: dict) -> dict:
    """Does the narration tell the source story once, in order? (owner 2026-10-23: Muchukunda told its ending twice and
    every per-scene check passed.) The LLM only EXTRACTS — the source's key events in order, then the key event each scene
    narrates — and code judges: event numbers must move forward (back = out_of_order; an event returning after others =
    repeated; an event no scene tells = missing). Asked to judge directly, the local model called the broken Muchukunda
    script fine. {"ok", "problems": [{type, scenes (1-based), detail}], "events", "tags"}."""
    import hashlib
    from services import director
    from db import db
    chunks = (story.get("script") or {}).get("chunks") or []
    # stability (2026-10-24): three runs on the same unchanged script gave ok / 1 problem / 3 problems — mostly because
    # the source's event list came out differently each time. The events are extracted once per source and cached;
    # the scene labelling runs twice and only problems found in BOTH runs count.
    src = str(story.get("source_text") or "")[:3000]
    key = hashlib.sha256(src.encode()).hexdigest()[:16]
    cached = (story.get("flow_events") or {}) if isinstance(story.get("flow_events"), dict) else {}
    if cached.get("key") == key and len(cached.get("events") or []) >= 3:
        events = cached["events"]
    else:
        ev = await director.ask(f"""SOURCE STORY:
{src}

List the 8-16 key events of this story in the order they happen, each as a short English phrase (max 8 words).
When something happens several times (three boons, three tests, a repeated pursuit), list EACH occurrence as its own event
("Yama grants the first boon", "Yama grants the second boon") — they are steps of the story, not repeats.
Return ONLY JSON: {{"events": ["...", "..."]}}""", system="You extract story structure precisely. JSON only.",
                                schema={"type": "object", "required": ["events"], "properties": {"events": {"type": "array", "items": {"type": "string"}}}},
                                local_session="story-flow")
        events = [str(e).strip() for e in ev.get("events") or [] if str(e).strip()][:16]
        if len(events) >= 3 and story.get("_id"):
            await db.stories.update_one({"_id": story["_id"]}, {"$set": {"flow_events": {"key": key, "events": events}}})
    if len(events) < 3:
        return {"ok": True, "problems": [], "skipped": "could not extract the source's events"}
    numbered = "\n".join(f"{k + 1}. {e}" for k, e in enumerate(events))
    lines = "\n".join(f"{i + 1}. {c.get('voiceover', '')}" for i, c in enumerate(chunks))
    runs = []
    for _ in range(2):
        tg = await director.ask(f"""KEY EVENTS (numbered, in story order):
{numbered}

SCENES (narration, in the order the video plays):
{lines}

For EVERY scene give the number of the key event it narrates, or 0 if it narrates none of them (an opening question,
general commentary, a lesson or a call to follow). Return ONLY JSON: {{"tags": [one integer per scene, {len(chunks)} in total]}}""",
                                system="You label scenes precisely. JSON only.",
                                schema={"type": "object", "required": ["tags"], "properties": {"tags": {"type": "array", "items": {"type": "integer"}}}},
                                local_session="story-flow")
        t_ = [int(t) if str(t).lstrip("-").isdigit() else 0 for t in tg.get("tags") or []]
        if len(t_) == len(chunks):
            runs.append(t_)
    if not runs:
        return {"ok": True, "problems": [], "skipped": "scene labels unreadable", "events": events}
    found = [_flow_problems(t_, events) for t_ in runs]
    sig = lambda p: (p["type"], tuple(p["scenes"]))
    agreed = [p for p in found[0] if len(found) == 1 or sig(p) in {sig(q) for q in found[1]}]
    return {"ok": not agreed, "problems": agreed, "events": events, "tags": runs[0], "runs": len(runs)}


def _flow_problems(tags: list, events: list) -> list:
    probs, seen_max, last_scene = [], 0, {}
    for i, t in enumerate(tags):
        if not 1 <= t <= len(events):
            continue
        if t < seen_max - 1:  # a step back of two or more events: told out of order
            probs.append({"type": "out_of_order", "scenes": [i + 1],
                          "detail": f"tells '{events[t - 1]}' after '{events[seen_max - 1]}' was already told"})
        elif t in last_scene and any(1 <= tags[j] <= len(events) and tags[j] != t for j in range(last_scene[t] + 1, i)):
            probs.append({"type": "repeated", "scenes": [last_scene[t] + 1, i + 1], "detail": f"'{events[t - 1]}' told again"})
        last_scene[t] = i
        seen_max = max(seen_max, t)
    told = set(tags)
    for k, e in enumerate(events):
        if k + 1 not in told and k not in (0, len(events) - 1):  # middle events must be told; first/last may be implied
            probs.append({"type": "missing", "scenes": [], "detail": f"never tells '{e}'"})
    return probs[:12]
