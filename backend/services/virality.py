"""Calibrated virality score, v2 (owner 2026-10-23: the old 95 for a broken Muchukunda script was the editor grading its
own edits; "set the parameters so the score really reflects the chances of going viral").

Built for this format — 4-10 min Hindi mythology videos on YouTube (+ Shorts/Reels cut from them) — whose reach is
decided by click-through (title/thumbnail), retention (first 30 s, then average view duration) and engagement/shares.
Each component predicts one of those. Most points are MEASURED by code; an independent critic (never the editor) scores
only the subjective parts and must quote the line behind each score. Measured defects cap the total.

  hook (20)        first-30-s retention: time-to-hook, opening question/shock, famous name early, dramatic first shot
  retention (25)   complete in-order story (flow check), rising beats, re-hooks ~every 60 s, 6-10 s scenes, no filler
  emotion (15)     high-arousal emotion and clear stakes (critic, with quotes)
  payoff (10)      twist + satisfying climax (critic) and the beats present
  topic (10)       famous deity (code) + lesser-known episode (critic)
  packaging (10)   click-through: curiosity title with a famous name, <= 70 chars; thumbnail text <= 4 words
  engagement (10)  question to the viewers, devotional sign-off, relatable lesson (critic)
  caps             repeated narration <= 50, storyline problems <= 55, sermon padding <= 60, fragments <= 70

The weights are informed priors; once published videos report real CTR / average view duration they should be re-fit.
score(story, flow) -> {"total", "components", "caps", "evidence", "version"}
"""
import re

VERSION = "v2-2026-10-23"
CAPS = {"duplicate_voiceovers": 50, "story_flow": 55, "sermon_padding": 60, "fragments": 70, "no_lesson": 75,
        "too_many_lessons": 75, "chunk_count_out_of_range": 70}
FAMOUS = re.compile(r"(कृष्ण|श्रीकृष्ण|शिव|महादेव|हनुमान|राम|श्रीराम|गणेश|गणपति|विष्णु|दुर्गा|काली|पार्वती|लक्ष्मी|सीता|"
                    r"अर्जुन|भीम|कर्ण|रावण|कार्तिकेय|इंद्र|नारद|Krishna|Shiva|Mahadev|Hanuman|Rama|Ganesha|Vishnu|Durga|"
                    r"Kali|Parvati|Lakshmi|Sita|Arjuna|Karna|Ravana|Indra|Narada)", re.I)
HOOK_OPEN = re.compile(r"(\?|क्या आप|क्या होगा|कभी सोचा|कल्पना कीजिए|सोचिए|रहस्य|अजीब|हैरान|डर|मौत|मृत्यु|श्राप|"
                       r"राख|विनाश|did you know|what if|secret)", re.I)
REHOOK = re.compile(r"(\?|लेकिन|परंतु|किंतु|तभी|अचानक|पर किसे पता था|कोई नहीं जानता था|आगे क्या हुआ|फिर जो हुआ|"
                    r"उन्हें नहीं पता था|रहस्य)", re.I)
VIEWER_Q = re.compile(r"(आप.{0,40}\?|कमेंट|बताइए|बताएं|लिखें|would you|comment)", re.I)
SIGNOFF = re.compile(r"(जय श्री|हर हर महादेव|जय बजरंगबली|जय सिया राम|जय गणेश|ॐ नमः|राधे राधे|जय माता)", re.I)
CURIOUS_TITLE = re.compile(r"(\?|रहस्य|secret|why|how|what|untold|unknown|truth|अनसुनी|सच|क्यों|कैसे|कौन|क्या|"
                           r"pride|curse|end|power|सबसे|पहली बार)", re.I)
DRAMATIC_SHOTS = {"close", "extreme_close", "low_angle", "dutch", "over_shoulder"}
SCHEMA = {"type": "object", "required": ["emotion", "stakes", "twist", "climax", "novelty", "relatable", "rehook_scenes"],
          "properties": {k: {"type": "object", "required": ["score", "quote"], "properties": {
              "score": {"type": "integer"}, "quote": {"type": "string"}}} for k in
              ("emotion", "stakes", "twist", "climax", "novelty", "relatable")} | {
              "rehook_scenes": {"type": "array", "items": {"type": "integer"}}}}


def _wps_seconds(text: str) -> float:
    return round(len(str(text or "").split()) / 2.4, 1)  # ~2.4 spoken Hindi words/s (Edge Madhur, today's narration)


async def critic(story: dict) -> dict:
    """Subjective parts only, each 0-10 with the quoted line that justifies it (no quote → at most 3)."""
    from services import director
    chunks = (story.get("script") or {}).get("chunks") or []
    lines = "\n".join(f"{i + 1}. {c.get('voiceover', '')}" for i, c in enumerate(chunks))
    prompt = f"""You are a strict YouTube strategist for Hindi mythology videos. Most scripts deserve 4-6. 10 = top 1%,
7 = clearly good, 5 = average, 3 = weak. For every score quote the exact line that justifies it ("none" → score <= 3).

Score this narration:
- emotion: high-arousal feeling (awe, devotion, fear, anger at injustice, triumph) the viewer actually feels
- stakes: clear stakes — who wants what and what is at risk
- twist: a genuine reversal the viewer did not see coming
- climax: a vivid, satisfying peak and resolution
- novelty: how fresh the episode feels to an Indian viewer who knows the famous stories (well-known retelling = 3-4)
- relatable: how much the lesson touches the viewer's own life
Also list rehook_scenes: scene numbers whose line opens a new question or cliffhanger that makes the viewer keep watching.

NARRATION (scene by scene):
{lines}

Return ONLY JSON: {{"emotion": {{"score": 0, "quote": ""}}, "stakes": {{...}}, "twist": {{...}}, "climax": {{...}},
"novelty": {{...}}, "relatable": {{...}}, "rehook_scenes": [scene numbers]}}"""
    out = await director.ask(prompt, system="You are a strict, evidence-based content critic. JSON only.", schema=SCHEMA,
                             local_session="virality-critic")
    res = {}
    flat = {str(k).lower(): v for k, v in (out.items() if isinstance(out, dict) else [])}
    if isinstance(out.get("scores"), dict):
        flat.update({str(k).lower(): v for k, v in out["scores"].items()})
    if not any(k in flat for k in ("emotion", "stakes", "twist")):
        print(f"[virality] critic reply not understood: {str(out)[:300]}", flush=True)
    for k in ("emotion", "stakes", "twist", "climax", "novelty", "relatable"):
        v = flat.get(k)
        if isinstance(v, (int, float, str)) and str(v).strip().isdigit():
            v = {"score": int(v), "quote": str(flat.get(f"{k}_quote") or "")}
        v = v if isinstance(v, dict) else {}
        try:
            sc = max(0, min(10, int(v.get("score") or 0)))
        except (TypeError, ValueError):
            sc = 0
        q = str(v.get("quote") or "").strip()
        if not q or q.lower() == "none" or len(q) < 6:
            sc = min(sc, 3)
        res[k] = {"score": sc, "quote": q[:160]}
    res["rehook_scenes"] = [int(x) for x in out.get("rehook_scenes") or [] if str(x).isdigit()]
    return res


async def score(story: dict, flow: dict = None) -> dict:
    import tasks
    sc = story.get("script") or {}
    chunks = sc.get("chunks") or []
    n = len(chunks) or 1
    target = int(story.get("target_seconds") or 90)
    vo = [str(c.get("voiceover") or "") for c in chunks]
    issues = tasks._script_quality_issues(sc, target)
    cr = await critic(story)
    comp, ev = {}, {}

    # hook (20): time-to-hook, opening question/shock, famous name in the first two scenes, dramatic first shot
    first = vo[0] if vo else ""
    secs = _wps_seconds(first)
    h = (6 if secs <= 8 else 3 if secs <= 12 else 0) + (6 if HOOK_OPEN.search(first) else 0) \
        + (4 if FAMOUS.search(" ".join(vo[:2])) else 0) + (4 if (chunks[0].get("shot") if chunks else "") in DRAMATIC_SHOTS else 0)
    comp["hook"], ev["hook"] = h, f"{secs}s to hook; '{first[:70]}'"

    # retention (25): in-order complete story, rising beats, re-hooks ~every 60 s, scene length, no filler
    r = 0
    flow_ok = bool(flow and flow.get("ok"))
    r += 8 if flow_ok else 0
    beats = [str(c.get("beat") or "").lower() for c in chunks]
    order_ok = bool(beats) and beats[0] == "hook" and "twist" in beats and "climax" in beats \
        and beats.index("twist") <= max(i for i, b in enumerate(beats) if b == "climax") \
        and all(b in ("lesson", "action", "story", "climax") for b in beats[-2:])
    r += 4 if order_ok else 0
    rehooks = set(cr["rehook_scenes"]) | {i + 1 for i, t in enumerate(vo[1:-2], start=1) if REHOOK.search(t)}
    need = max(1, round(target / 60))
    r += round(6 * min(1.0, len(rehooks) / need))
    per_scene = target / n
    r += 4 if 6 <= per_scene <= 10 else 2 if 4 <= per_scene <= 13 else 0
    r += 3 if not ({"duplicate_voiceovers", "sermon_padding", "fragments", "repetitive_visuals"} & set(issues)) else 0
    comp["retention"], ev["retention"] = r, f"flow {'ok' if flow_ok else 'not ok'}, beats {'ok' if order_ok else 'off'}, {len(rehooks)}/{need} re-hooks, {per_scene:.1f}s/scene"

    # emotion & stakes (15) and payoff (10): critic
    comp["emotion"] = round(15 * (cr["emotion"]["score"] + cr["stakes"]["score"]) / 20)
    ev["emotion"] = f"emotion {cr['emotion']['score']}: {cr['emotion']['quote'][:60]} | stakes {cr['stakes']['score']}"
    comp["payoff"] = round(10 * (cr["twist"]["score"] + cr["climax"]["score"]) / 20)
    ev["payoff"] = f"twist {cr['twist']['score']}: {cr['twist']['quote'][:60]} | climax {cr['climax']['score']}"

    # topic (10): famous deity (code) + lesser-known episode (critic)
    fam = 5 if FAMOUS.search(" ".join(vo)) else 2
    comp["topic"] = fam + round(5 * cr["novelty"]["score"] / 10)
    ev["topic"] = f"famous name {'yes' if fam == 5 else 'no'}, novelty {cr['novelty']['score']}"

    # packaging (10): click-through
    title = str(story.get("title_english") or sc.get("title_english") or "")
    title_hi = str(story.get("title_hindi") or sc.get("title_hindi") or "")
    thumb = str(sc.get("thumbnail_text") or (story.get("meta") or {}).get("thumbnail_text") or "")
    p = (3 if title else 0) + (2 if title and len(title) <= 70 else 0) + (2 if FAMOUS.search(title + " " + title_hi) else 0) \
        + (2 if CURIOUS_TITLE.search(title + " " + title_hi) else 0) + (1 if not thumb or len(thumb.split()) <= 4 else 0)
    comp["packaging"], ev["packaging"] = p, f"title '{title[:60]}'"

    # engagement & shares (10)
    tail = " ".join(vo[-3:])
    e = (4 if VIEWER_Q.search(" ".join(vo)) else 0) + (2 if SIGNOFF.search(tail) else 0) + round(4 * cr["relatable"]["score"] / 10)
    comp["engagement"], ev["engagement"] = e, f"viewer question {'yes' if VIEWER_Q.search(' '.join(vo)) else 'no'}, sign-off {'yes' if SIGNOFF.search(tail) else 'no'}, relatable {cr['relatable']['score']}"

    total = sum(comp.values())
    caps = {k: CAPS[k] for k in issues if k in CAPS}
    if flow is not None and not flow_ok:
        caps["story_flow"] = CAPS["story_flow"]
    if caps:
        total = min(total, min(caps.values()))
    critic_ok = any(cr[k]["score"] > 0 for k in ("emotion", "stakes", "twist", "climax"))
    return {"total": int(total), "components": comp, "caps": caps, "evidence": ev, "version": VERSION,
            "critic_ok": critic_ok, "critic": {k: v for k, v in cr.items() if k != "rehook_scenes"}}
