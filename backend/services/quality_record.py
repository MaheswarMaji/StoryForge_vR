"""Quality record of every video (owner 2026-10-24: "the pipeline should be robust enough to produce quality videos
every time" — not one good video).

After each final quality gate the stage-by-stage numbers are stored in db.quality_records and compared with the recent
videos; a stage that falls below its calibrated level is flagged in the Telegram report, so drift is seen on the first
video it touches instead of on a spoiled one weeks later.

Calibrated levels (bench 2026-10-24, Qwen stills_v002 + frame text, 43 scenes):
  first-pass clean stills ≥ 70 %   (bench 74 %; before calibration 53 %)
  after repairs           ≥ 90 %   (bench ~88 % before the crowd-duplicate check)
  safe shots              ≤ 10 %   (a last-resort single-character shot; many means the ladder is failing)
"""
from datetime import datetime

from db import db

LEVELS = {"first_pass_clean": 0.70, "after_repair_clean": 0.90}
SAFE_SHOT_MAX = 0.10


def measure(story: dict, rep: dict) -> dict:
    media = story.get("media") or {}
    fq = media.get("frame_qc") or {}
    n = len(fq) or len((story.get("script") or {}).get("chunks") or [])
    first = sum(1 for v in fq.values() if v.get("ok", True) and not v.get("attempts") and not v.get("skipped"))
    after = sum(1 for v in fq.values() if v.get("ok", True))
    acts = [a for v in fq.values() for a in (v.get("actions") or [])]
    sc = story.get("script") or {}
    vs = sc.get("viral_score") or {}
    failed = [c["name"] for c in rep.get("checks") or [] if c.get("blocking") and not c.get("ok")]
    return {
        "story_id": story["_id"], "title": story.get("title_english") or story.get("title_hindi") or story["_id"],
        "at": datetime.utcnow(), "scenes": n,
        "first_pass_clean": round(first / n, 3) if fq else None,   # no stills checked = no data, not 0 %
        "after_repair_clean": round(after / n, 3) if fq else None,
        "repairs": sum(1 for v in fq.values() if v.get("attempts")),
        "safe_shots": sum(1 for a in acts if a.startswith("safe shot")),
        "reverted_removals": sum(1 for a in acts if a.startswith("removal reverted")),
        "qc_skipped": sum(1 for v in fq.values() if v.get("skipped")),
        "storyline_ok": (sc.get("flow") or {}).get("ok"),
        "storyline_checked": not (sc.get("flow") or {}).get("skipped"),
        "virality": vs.get("total"), "virality_caps": vs.get("caps") or {}, "critic_ok": vs.get("critic_ok"),
        "final_ok": bool(rep.get("ok")), "final_score": rep.get("score"), "final_failed": failed,
        "auto_repairs": int(media.get("auto_repairs") or 0),
    }


def drift(m: dict, recent: list) -> list:
    """Stages below their calibrated level, or clearly below the recent videos."""
    out = []
    for k, lvl in LEVELS.items():
        v = m.get(k)
        if v is None:
            continue
        if v < lvl:
            out.append(f"{k.replace('_', ' ')} {v:.0%} < calibrated {lvl:.0%}")
        prev = [r.get(k) for r in recent if r.get(k) is not None]
        if len(prev) >= 3 and v < sum(prev) / len(prev) - 0.15:
            out.append(f"{k.replace('_', ' ')} {v:.0%} vs recent average {sum(prev) / len(prev):.0%}")
    if m["scenes"] and m["safe_shots"] / m["scenes"] > SAFE_SHOT_MAX:
        out.append(f"{m['safe_shots']} safe shots of {m['scenes']} scenes — the repair ladder is failing")
    if m["qc_skipped"]:
        out.append(f"character QC skipped on {m['qc_skipped']} scenes")
    if m["storyline_checked"] is False:
        out.append("storyline check did not run")
    if m["critic_ok"] is False:
        out.append("virality critic unavailable — score is the measured part only")
    return out


async def record(story: dict, rep: dict) -> dict:
    m = measure(story, rep)
    recent = await db.quality_records.find({"story_id": {"$ne": m["story_id"]}}).sort("at", -1).to_list(10)
    m["drift"] = drift(m, recent)
    await db.quality_records.insert_one(dict(m))
    try:
        from health import telegram
        pct = lambda v: "–" if v is None else f"{v:.0%}"
        telegram(
            f"{'✅' if m['final_ok'] else '⛔'} StoryForge quality record — “{m['title']}”\n"
            f"Final gate: {'PASS' if m['final_ok'] else 'FAIL ' + ', '.join(m['final_failed'])} ({m['final_score']}/100)\n"
            f"Virality v2: {m['virality']}{' (caps ' + str(m['virality_caps']) + ')' if m['virality_caps'] else ''}\n"
            f"Storyline: {'ok' if m['storyline_ok'] else 'PROBLEMS' if m['storyline_ok'] is False else 'not checked'}\n"
            f"Stills: first pass {pct(m['first_pass_clean'])}, after repair {pct(m['after_repair_clean'])}, "
            f"{m['repairs']} repaired, {m['safe_shots']} safe shots\n"
            + ("⚠️ Drift: " + "; ".join(m["drift"]) if m["drift"] else "All stages at their calibrated level."))
    except Exception as e:
        print(f"[quality] telegram skipped: {str(e)[:120]}", flush=True)
    print(f"[quality] {m['story_id']}: final {'PASS' if m['final_ok'] else 'FAIL'} virality {m['virality']} "
          f"first-pass {m['first_pass_clean']} after-repair {m['after_repair_clean']} drift {m['drift']}", flush=True)
    return m
