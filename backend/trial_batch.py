"""Run several trial variants back-to-back and compare the results.

Usage:
    python trial_batch.py monkey ghost cricket flood
    python trial_batch.py --all
"""
import argparse
import asyncio
import json
import time
from datetime import datetime

from db import db
from trial_run2 import _VARIANTS, main as single_run_main  # noqa: F401


async def _run_one(variant: str) -> dict:
    """Invoke the trial for one variant and return a summary dict."""
    import sys
    from trial_run2 import main as trial_main

    # Reuse the trial's own arg parser by faking argv
    saved = sys.argv
    sys.argv = ["trial_run2.py", "--variant", variant]
    try:
        t0 = time.monotonic()
        await trial_main()
        elapsed = time.monotonic() - t0
    finally:
        sys.argv = saved

    # Locate the story we just created
    story = await db.stories.find_one(
        {"title_english": {"$in": [_title_for(variant)]}},
        sort=[("created_at", -1)],
    )
    if not story:
        return {"variant": variant, "error": "story not found after run",
                "elapsed": elapsed}

    chunks = (story.get("script") or {}).get("chunks") or []
    return {
        "variant":    variant,
        "story_id":   story["_id"],
        "title":      story.get("title_english"),
        "elapsed":    elapsed,
        "status":     story.get("status"),
        "chunks":     len(chunks),
        "cast_count": len(story.get("characters") or []),
        "viral_total": ((story.get("script") or {}).get("viral_score") or {}).get("total"),
        "qa_score":   (story.get("qa") or {}).get("score"),
        "qa_passed":  (story.get("qa") or {}).get("passed"),
        "cost_llm":   (story.get("cost") or {}).get("llm"),
        "final_size": _final_size(story["_id"]),
    }


def _title_for(variant: str) -> str:
    return {
        "wolf":    "Trial Run Story",
        "peacock": "The Peacock's Feather",
        "river":   "The River's Debt",
        "monkey":  "The Monkey and the Mirror",
        "ghost":   "The Last Bus Home",
        "cricket": "The Gully Cricket Wager",
        "flood":   "The Boy Who Read the River",
    }[variant]


def _final_size(story_id: str) -> str:
    from pathlib import Path
    p = Path("media/final") / f"{story_id}.mp4"
    if not p.exists():
        return "-"
    mb = p.stat().st_size / (1024 * 1024)
    return f"{mb:.1f}MB"


async def _main():
    ap = argparse.ArgumentParser()
    ap.add_argument("variants", nargs="*", help="variant names")
    ap.add_argument("--all", action="store_true", help="run every variant")
    args = ap.parse_args()

    variants = sorted(_VARIANTS.keys()) if args.all else args.variants
    if not variants:
        ap.error("pass at least one variant name (or --all)")

    results = []
    started = datetime.now()
    for v in variants:
        if v not in _VARIANTS:
            print(f"[batch] skipping unknown variant: {v}")
            continue
        print(f"\n{'=' * 70}\n[batch] {datetime.now():%H:%M:%S}  starting: {v}\n{'=' * 70}",
              flush=True)
        try:
            r = await _run_one(v)
        except Exception as e:
            r = {"variant": v, "error": f"{type(e).__name__}: {e}"}
        results.append(r)
        print(f"[batch] {v} done: {r}", flush=True)

    print(f"\n{'=' * 70}\n[batch] SUMMARY  ({datetime.now() - started} total)\n{'=' * 70}")
    hdr = f"{'variant':<10} {'time':>7} {'chunks':>7} {'cast':>5} {'viral':>6} {'qa':>5} {'size':>8}  status"
    print(hdr)
    print("-" * len(hdr))
    for r in results:
        if "error" in r:
            print(f"{r['variant']:<10} {'ERR':>7}  {r['error'][:60]}")
            continue
        print(f"{r['variant']:<10} {r['elapsed']:>6.0f}s {r['chunks']:>7} "
              f"{r['cast_count']:>5} {str(r['viral_total'] or '-'):>6} "
              f"{str(r['qa_score'] or '-'):>5} {r['final_size']:>8}  {r['status']}")

    # Persist the batch as one document for later reference
    await db.trial_batches.insert_one({
        "started_at": started,
        "finished_at": datetime.now(),
        "results": results,
    })
    print(f"\n[batch] saved to db.trial_batches")


if __name__ == "__main__":
    asyncio.run(_main())
