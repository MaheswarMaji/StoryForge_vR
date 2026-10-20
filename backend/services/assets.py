"""2D asset library: idle-time generation, ingest and lookup (owner request 2026-10-20).

Catalog: services/asset_catalog.py (backgrounds + elements) × art styles (render_opts.ART_STYLES) × VARIANTS.
tick() — run every 5 min by tools/asset_tick.py (systemd timer storyforge-assets):
  1. ingest finished batches: copy into STORAGE_ROOT/assets/<style>/<category>/, numeric QC, transparent cut-out for
     elements (CPU, tools/cutout.py in env asr-v001), one db.assets document per asset
  2. if generation is not paused, none of our batches is pending and the GPU is IDLE (studio queue has nothing queued or
     running, no hold, nvidia-smi quiet) → submit the next BATCH missing assets as ONE studio job at priority 9
     (lowest). A batch takes ~2-3 min, so anything submitted later waits at most that long.
"""
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from db import db
from models import utcnow
from services import asset_catalog as C
from services import render_opts

TOOL = "studio_storyforge_assets_v001/assets.py"
BATCH = int(os.environ.get("ASSET_BATCH", "8"))
PRIORITY = 9
STYLE_ORDER = ["painterly_cinematic", "anime_2d", "amar_chitra_katha", "watercolor_storybook", "miniature", "pattachitra"]
ASR_PY = Path.home() / "studio/runtime/envs/asr-v001/bin/python"
CUTOUT = Path(__file__).resolve().parent.parent / "tools" / "cutout.py"


def _paths():
    from services.studio_video import _paths as vp
    p = vp()
    p["tool"] = p["root"] / "tools" / TOOL
    p["out"] = p["root"] / "projects" / "storyforge_assets"
    return p


def asset_dir() -> Path:
    from services.storage import STORAGE_ROOT
    return STORAGE_ROOT / "assets"


def key(style: str, category: str, slug: str, v: int) -> str:
    return f"{style}/{category}/{slug}_{v}"


def plan() -> list:
    """Every catalog item, most useful first: variant 1 before 2, then style order, then catalog order."""
    items = []
    for v in range(1, C.VARIANTS + 1):
        for s_rank, style in enumerate(STYLE_ORDER):
            for category, (kind, subjects) in C.CATALOG.items():
                for slug, subject in subjects:
                    items.append({"key": key(style, category, slug, v), "style": style, "category": category, "slug": slug,
                                  "kind": kind, "subject": subject, "variant": v})
    return items


def prompt(it: dict) -> str:
    suffix = C.BACKGROUND_SUFFIX if it["kind"] == "background" else C.ELEMENT_SUFFIX
    return f"{render_opts.ART_STYLES[it['style']]}{render_opts.FULL_BLEED}. {it['subject'][0].upper()}{it['subject'][1:]}. {suffix}."


def _job_id(it: dict) -> str:
    return hashlib.sha1(it["key"].encode()).hexdigest()[:12]


async def missing(limit: int) -> list:
    have = {d["_id"] async for d in db.assets.find({}, {"_id": 1})}
    bad = {d["_id"] async for d in db.asset_failures.find({"attempts": {"$gte": 2}}, {"_id": 1})}
    pending = set()
    async for b in db.asset_batches.find({"status": "submitted"}):
        pending |= {i["key"] for i in b["items"]}
    return [it for it in plan() if it["key"] not in have | bad | pending][:limit]


# ---------- GPU idle gate ----------
def gpu_idle() -> tuple:
    from services.studio_video import _read
    p = _paths()
    if p["hold"].exists():
        return False, "studio queue on hold"
    for f in p["jobs"].glob("*.json"):
        st = (_read(f) or {}).get("status")
        if st in ("queued", "running", "retry_pending"):
            return False, f"studio queue busy ({f.stem[:40]} {st})"
    try:
        q = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=20).stdout.strip().split(",")
        mem, util = int(q[0]), int(q[1])
    except Exception as e:
        return False, f"nvidia-smi: {e}"
    if mem > 1500 or util > 10:
        return False, f"GPU in use ({mem} MiB, {util}%)"
    return True, "idle"


async def paused() -> bool:
    return bool(((await db.settings.find_one({"key": "asset_gen"})) or {}).get("paused"))


async def submit(items: list) -> str:
    from services.studio_video import _write
    p = _paths()
    if not p["tool"].exists():
        raise RuntimeError("asset tool not installed")
    bid = f"sf_assets_{time.strftime('%Y%m%d_%H%M%S')}"
    out = p["out"] / bid
    spec = {"out_dir": str(out), "items": [{"id": _job_id(it), "prompt": prompt(it),
                                             "width": C.SIZES[it["kind"]][0], "height": C.SIZES[it["kind"]][1],
                                             "seed": int(hashlib.sha256(it["key"].encode()).hexdigest()[:8], 16)} for it in items]}
    spec_file, job_file = p["specs"] / f"{bid}.spec.json", p["jobs"] / f"{bid}.json"
    spec_file.write_text(json.dumps(spec, indent=2, ensure_ascii=False))
    _write(job_file, {"id": bid, "priority": PRIORITY, "spec_path": str(spec_file),
                      "spec_sha256": hashlib.sha256(spec_file.read_bytes()).hexdigest(), "n_images": len(items),
                      "est_min": 1 + len(items) // 3, "depends_on": [], "status": "queued", "source": "storyforge",
                      "out_dir": str(out), "cmd": [str(p["python"]), str(p["tool"]), "--spec", str(spec_file)],
                      "name_prefix": "asset_", "qc": [],
                      "notes": f"StoryForge asset library batch ({len(items)} images, idle-time, lowest priority)"})
    await db.asset_batches.insert_one({"_id": bid, "items": items, "status": "submitted", "out_dir": str(out),
                                       "submitted_at": utcnow()})
    return bid


# ---------- ingest ----------
def _numeric_ok(path: Path) -> bool:
    from PIL import Image, ImageStat
    with Image.open(path) as im:
        st = ImageStat.Stat(im.convert("L"))
    return st.stddev[0] > 12 and 8 < st.mean[0] < 248   # not blank / flat / black / white


def _cutout(src: Path, dst: Path) -> dict:
    r = subprocess.run([str(ASR_PY), str(CUTOUT), str(src), str(dst)], capture_output=True, text=True, timeout=300)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "error": r.stderr[-200:]}


async def ingest() -> int:
    from services.studio_video import _read
    p, n = _paths(), 0
    async for b in db.asset_batches.find({"status": "submitted"}):
        out = Path(b["out_dir"])
        info = _read(out / "assets.json")
        job = _read(p["jobs"] / f"{b['_id']}.json") or {}
        if not info and job.get("status") not in ("failed", "blocked", "cancelled") and not str(job.get("status")).startswith("refused"):
            continue  # still queued / running
        for it in b["items"]:
            src = out / f"{_job_id(it)}.png"
            dst_dir = asset_dir() / it["style"] / it["category"]
            dst_dir.mkdir(parents=True, exist_ok=True)
            dst = dst_dir / f"{it['slug']}_{it['variant']}.png"
            ok, doc = src.exists() and _numeric_ok(src), None
            if ok:
                dst.write_bytes(src.read_bytes())
                doc = {"_id": it["key"], **{k: it[k] for k in ("style", "category", "slug", "kind", "subject", "variant")},
                       "path": str(dst), "prompt": prompt(it), "created_at": utcnow()}
                if it["kind"] == "element":
                    cut = dst.with_name(f"{dst.stem}_cut.png")
                    res = await _to_thread(_cutout, dst, cut)
                    ok = bool(res.get("ok"))
                    doc.update(cutout=str(cut) if ok else "", coverage=res.get("coverage"))
                    if not ok:
                        dst.unlink(missing_ok=True)
                        cut.unlink(missing_ok=True)
            if ok:
                await db.assets.replace_one({"_id": it["key"]}, doc, upsert=True)
                n += 1
            else:
                await db.asset_failures.update_one({"_id": it["key"]}, {"$inc": {"attempts": 1}, "$set": {"at": utcnow()}},
                                                   upsert=True)
        await db.asset_batches.update_one({"_id": b["_id"]}, {"$set": {"status": "ingested", "ingested_at": utcnow(),
                                                                       "job_status": job.get("status")}})
    return n


async def _to_thread(fn, *a):
    import asyncio
    return await asyncio.to_thread(fn, *a)


async def tick() -> dict:
    got = await ingest()
    if await paused():
        return {"ingested": got, "submitted": None, "reason": "paused"}
    if await db.asset_batches.count_documents({"status": "submitted"}):
        return {"ingested": got, "submitted": None, "reason": "batch pending"}
    idle, why = gpu_idle()
    if not idle:
        return {"ingested": got, "submitted": None, "reason": why}
    items = await missing(BATCH)
    if not items:
        return {"ingested": got, "submitted": None, "reason": "library complete"}
    return {"ingested": got, "submitted": await submit(items), "reason": "GPU idle"}


async def stats() -> dict:
    total = len(plan())
    done = await db.assets.count_documents({})
    by = {}
    async for d in db.assets.aggregate([{"$group": {"_id": {"style": "$style", "kind": "$kind"}, "n": {"$sum": 1}}}]):
        by.setdefault(d["_id"]["style"], {})[d["_id"]["kind"]] = d["n"]
    pending = await db.asset_batches.find_one({"status": "submitted"})
    return {"planned": total, "done": done, "by_style": by, "paused": await paused(),
            "pending_batch": pending["_id"] if pending else None}


def match_background(text: str, style: str):
    """Best library background for a scene description (keyword overlap with the subject); None when nothing fits."""
    import re
    words = set(re.findall(r"[a-z]{4,}", (text or "").lower()))
    best, score = None, 0
    for category, (kind, subjects) in C.CATALOG.items():
        if kind != "background":
            continue
        for slug, subject in subjects:
            s = len(words & set(re.findall(r"[a-z]{4,}", subject.lower() + " " + slug.replace("_", " "))))
            if s > score:
                best, score = (category, slug), s
    return best if score >= 2 else None
