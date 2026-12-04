"""Ages of India: the period design guide (plan section 6) and the YouTube description (plan section 9).

period_bible(episode, sheet)  ~150 words on clothing, armour, weapons, architecture and palette of the episode's period
                              and region — drawn from the facts sheet (eyewitness descriptions first), fed into every
                              painting prompt (history_render.painting_prompt) and stored as story.period_bible
description(story, meta)      summary, chapters from the real scene timeline (first at 0:00, each >= 10 s), the books
                              used with links, photo credits"""
import json

CHAPTER_TITLES = {"cold_open": "Intro", "where_when": "Where and when", "act1": "The rise", "act2": "The conflict",
                  "act3": "The turning point", "legacy": "What survives"}

BIBLE_SYSTEM = ("You are the production designer of a history documentary. Write a precise visual reference for "
                "painters: only what fits the period and region; prefer what the eyewitness sources describe. "
                "Return JSON only.")


async def period_bible(episode: dict, sheet: dict) -> dict:
    from services import gemini_text
    facts = "\n".join(f"{f['id']}: {f.get('fact')} — “{f.get('quote')}”" for f in sheet.get("facts") or [])
    res = await gemini_text.json_call("history-bible", BIBLE_SYSTEM,
                                      f"EPISODE: {episode['title']}\nFACTS:\n{facts}\n\n"
                                      'Return {"text": "about 150 words: men\'s and women\'s clothing and headwear, '
                                      'jewellery, armour and weapons, horses/elephants, architecture and building '
                                      'materials, colour palette — concrete nouns, no story", "facts": ["F.."]}')
    return {"text": str((res or {}).get("text") or "")[:1400], "facts": (res or {}).get("facts") or []}


def _mmss(t: float) -> str:
    t = int(max(0, t))
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


async def chapters(story: dict) -> list:
    """[(seconds, title)] at the first scene of each section, from the final video's real timeline."""
    from services import subtitles
    layout = await subtitles.scene_layout(story)
    chunks = (story.get("script") or {}).get("chunks") or []
    out, seen = [], set()
    for sc in layout:
        sec = chunks[sc["i"]].get("section")
        title = CHAPTER_TITLES.get(sec)
        if title and title not in seen:
            seen.add(title)
            out.append((0.0 if not out else sc["start"], title))
    # YouTube: first chapter at 0:00, at least three, each at least 10 seconds
    keep = [c for k, c in enumerate(out) if k == 0 or c[0] - out[k - 1][0] >= 10]
    return keep if len(keep) >= 3 else []


async def description(story: dict, meta: dict) -> str:
    parts = [str((meta or {}).get("description") or "").strip()]
    ch = await chapters(story)
    if ch:
        parts.append("Chapters\n" + "\n".join(f"{_mmss(t)} {title}" for t, title in ch))
    srcs = (story.get("research") or {}).get("sources") or []
    if srcs:
        parts.append("Sources (every fact in this episode is taken from these books)\n" + "\n".join(
            f"• {s['author']}, {s['title']} ({s['year']}) — {s['url']}" for s in srcs))
    credits = ((story.get("media") or {}).get("photo_credits") or {}).values()
    if credits:
        parts.append("Photographs\n" + "\n".join(f"• {c['credit_line']} — {c['page']}" for c in credits))
    parts.append("Paintings and narration are AI-assisted; maps are drawn from Natural Earth data.")
    return "\n\n".join(p for p in parts if p)[:4800]
