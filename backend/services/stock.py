"""Stock-footage mode: free Pexels / Pixabay videos matched to each scene (no image generation, no GPU).

Queries come from one local-LLM call for the whole script (2-3 short English searches per scene); the simple keyword
extractor is the fallback. Downloads are cached in media/stock_cache by provider id, so re-renders, language versions
and variants never download the same clip twice. Each pick records its source page and author for attribution.
"""
import asyncio
import os
import re
from pathlib import Path

import httpx

from services.ocr import MEDIA_ROOT
from services.pexels import _keywords

CACHE = MEDIA_ROOT / "stock_cache"
_DL_SEM = asyncio.Semaphore(3)


def _key(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def configured() -> dict:
    return {"pexels": bool(_key("PEXELS_API_KEY")), "pixabay": bool(_key("PIXABAY_API_KEY"))}


def _orientation(w: int, h: int) -> str:
    return "portrait" if h > w * 1.1 else "landscape" if w > h * 1.1 else "square"


async def scene_queries(chunks: list) -> list:
    """[[query, ...] per scene]. One LLM call; per-scene keyword fallback for anything missing."""
    from services import llm

    scenes = "\n".join(f"{i}: {str(c.get('video_prompt') or c.get('visual') or c.get('voiceover') or '')[:300]}"
                       for i, c in enumerate(chunks))
    out = [[] for _ in chunks]
    try:
        data = await llm.ask_json_fast(
            "You pick stock-footage searches. For each numbered scene give 3 short ENGLISH search phrases (2-4 words, "
            "concrete visible things: subject, action, place; no names of people or deities, no art styles) that would find "
            "a real video clip on Pexels. Most specific first, broadest last. Reply JSON: {\"scenes\": [{\"index\": 0, "
            "\"queries\": [\"...\", \"...\", \"...\"]}]}",
            scenes, session="stock-queries")
        for s in (data or {}).get("scenes") or []:
            try:
                i = int(s.get("index"))
            except (TypeError, ValueError):
                continue
            if 0 <= i < len(out):
                out[i] = [q.strip()[:60] for q in (s.get("queries") or []) if isinstance(q, str) and q.strip()][:3]
    except Exception as e:
        print(f"[stock] query LLM unavailable, using keywords: {str(e)[:120]}", flush=True)
    for i, c in enumerate(chunks):
        kw = _keywords(c.get("video_prompt") or c.get("visual") or "", 4)
        if kw not in out[i]:
            out[i].append(kw)
    return out


async def _pexels(c, query: str, orient: str) -> list:
    r = await c.get("https://api.pexels.com/videos/search",
                    params={"query": query, "per_page": 12, "orientation": orient},
                    headers={"Authorization": _key("PEXELS_API_KEY")})
    r.raise_for_status()
    out = []
    for v in r.json().get("videos", []):
        files = [f for f in v.get("video_files", []) if f.get("link") and f.get("width") and f.get("height")]
        if not files:
            continue
        out.append({"provider": "pexels", "id": f"pexels_{v['id']}", "duration": float(v.get("duration") or 0),
                    "files": [(f["width"], f["height"], f["link"]) for f in files],
                    "page": v.get("url", ""), "author": (v.get("user") or {}).get("name", "")})
    return out


async def _pixabay(c, query: str, orient: str) -> list:
    r = await c.get("https://pixabay.com/api/videos/", params={"key": _key("PIXABAY_API_KEY"), "q": query[:100],
                                                               "per_page": 20, "safesearch": "true"})
    r.raise_for_status()
    out = []
    for v in r.json().get("hits", []):
        files = [(f.get("width"), f.get("height"), f.get("url")) for f in (v.get("videos") or {}).values()
                 if f.get("url") and f.get("width") and f.get("height")]
        files = [f for f in files if _orientation(f[0], f[1]) == orient]
        if not files:
            continue
        out.append({"provider": "pixabay", "id": f"pixabay_{v['id']}", "duration": float(v.get("duration") or 0),
                    "files": files, "page": v.get("pageURL", ""), "author": v.get("user", "")})
    return out


def _best_file(files: list, W: int, H: int):
    """Smallest rendition that still covers the canvas; else the largest available."""
    covering = [f for f in files if f[0] >= W * 0.95 and f[1] >= H * 0.95]
    if covering:
        return min(covering, key=lambda f: f[0] * f[1])
    return max(files, key=lambda f: f[0] * f[1])


async def _download(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 10_000:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    async with _DL_SEM, httpx.AsyncClient(timeout=180, follow_redirects=True) as c:
        async with c.stream("GET", url) as r:
            r.raise_for_status()
            with open(tmp, "wb") as fh:
                async for chunk in r.aiter_bytes(1 << 16):
                    fh.write(chunk)
    tmp.replace(dest)
    return dest


async def fetch_clip(queries: list, W: int, H: int, min_dur: float, used: set) -> dict:
    """Best unused clip for the scene: right orientation, long enough if possible. Returns a pick dict (with "path")
    or {} when nothing matched."""
    orient = _orientation(W, H)
    cfg = configured()
    async with httpx.AsyncClient(timeout=40) as c:
        for q in queries:
            if not q:
                continue
            cands = []
            for name, fn in (("pexels", _pexels), ("pixabay", _pixabay)):
                if not cfg[name]:
                    continue
                try:
                    cands += await fn(c, q, orient)
                except Exception as e:
                    print(f"[stock] {name} search '{q}' failed: {str(e)[:120]}", flush=True)
            cands = [v for v in cands if v["id"] not in used]
            if not cands:
                continue
            # prefer clips that cover the narration without looping, then the shortest such (tighter subject)
            cands.sort(key=lambda v: (v["duration"] < min_dur, v["duration"] if v["duration"] >= min_dur else -v["duration"]))
            for v in cands[:3]:
                fw, fh, url = _best_file(v["files"], W, H)
                try:
                    path = await _download(url, CACHE / f"{v['id']}_{fw}x{fh}.mp4")
                except Exception as e:
                    print(f"[stock] download {v['id']} failed: {str(e)[:120]}", flush=True)
                    continue
                used.add(v["id"])
                return {"path": str(path), "provider": v["provider"], "id": v["id"], "query": q, "orient": orient,
                        "duration": v["duration"], "page": v["page"], "author": v["author"]}
    return {}


def attribution(picks: dict) -> str:
    """Credit line for the video description (not legally required by Pexels/Pixabay, but appreciated)."""
    names = sorted({f"{p.get('author')} ({p.get('provider', '').title()})" for p in picks.values() if p.get("author")})
    return ("Stock footage: " + ", ".join(names)) if names else ""


def safe_name(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower())[:40]
