"""Real photographs for Ages of India (plan section 6): monuments, coins, inscriptions from Wikimedia Commons, only
under licences that allow use in a monetised video with credit — public domain, CC0, CC BY, CC BY-SA. Never NC
(non-commercial), ND (no derivatives — we crop and move the camera) or fair-use files.

search(query)  candidates [{title, url, width, height, licence, author, credit, page}] best first
fetch(c, dir)  downloads one (≤ 2560 px wide) and writes <file>.json with its credit line
credit_line(c) "Photo: <author> / Wikimedia Commons, <licence>" — on screen (history_cards.credit) and in the description"""
import json
import re
import urllib.parse
from pathlib import Path

import httpx

API = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "StoryForge-history/1.0 (documentary research tool)"}
OK = re.compile(r"^(public domain|pd\b|pd-|cc0|cc by(-sa)? ?\d|cc-by(-sa)?-\d|attribution|no restrictions)", re.I)
BAD = re.compile(r"\b(nc|nd|noncommercial|no derivatives|fair use|non-free)\b", re.I)
MIN_WIDTH = 1600


def _strip(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", str(html or "")).split())


def allowed(licence: str) -> bool:
    return bool(licence) and bool(OK.search(licence.strip())) and not BAD.search(licence)


def search(query: str, limit: int = 20) -> list:
    params = {"action": "query", "format": "json", "generator": "search", "gsrnamespace": "6", "gsrsearch": query,
              "gsrlimit": str(limit), "prop": "imageinfo", "iiprop": "url|size|extmetadata|mime", "iiurlwidth": "2560"}
    r = httpx.get(API, params=params, headers=UA, timeout=60)
    r.raise_for_status()
    out = []
    for p in ((r.json().get("query") or {}).get("pages") or {}).values():
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        lic = _strip((meta.get("LicenseShortName") or {}).get("value"))
        if info.get("mime") not in ("image/jpeg", "image/png", "image/tiff") or not allowed(lic):
            continue
        if int(info.get("width") or 0) < MIN_WIDTH:
            continue
        out.append({"title": p.get("title"), "url": info.get("thumburl") or info.get("url"), "width": info.get("width"),
                    "height": info.get("height"), "licence": lic,
                    "author": _strip((meta.get("Artist") or {}).get("value"))[:120] or "unknown",
                    "credit": _strip((meta.get("Credit") or {}).get("value"))[:200],
                    "description": _strip((meta.get("ImageDescription") or {}).get("value"))[:300],
                    "page": info.get("descriptionurl") or f"https://commons.wikimedia.org/wiki/{urllib.parse.quote(p['title'])}",
                    "index": p.get("index", 99)})
    # landscape first (16:9 frames), then the search's own order
    return sorted(out, key=lambda c: (c["width"] < c["height"], c["index"]))


def credit_line(c: dict) -> str:
    author = re.sub(r"\s+", " ", c.get("author") or "unknown")[:60]
    return f"Photo: {author} / Wikimedia Commons, {c['licence']}"


def fetch(c: dict, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^\w.-]+", "_", c["title"].split(":", 1)[-1])[:90]
    out = folder / name
    if not out.exists():
        with httpx.stream("GET", c["url"], headers=UA, timeout=120, follow_redirects=True) as r:
            r.raise_for_status()
            with out.open("wb") as f:
                for block in r.iter_bytes():
                    f.write(block)
    Path(f"{out}.json").write_text(json.dumps({**c, "credit_line": credit_line(c)}, ensure_ascii=False, indent=1))
    return out
