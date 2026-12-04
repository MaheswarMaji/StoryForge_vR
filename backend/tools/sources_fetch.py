"""Historians' books for the Ages of India channel (owner 2026-11-21: "for more authentic sources refer books pdf
freely available by great historians"). Downloads each archive.org item's PDF, extracts text PAGE BY PAGE (so every
fact can cite book + page) and keeps a catalog.

usage: python tools/sources_fetch.py            # fetch everything in CATALOG not yet on disk
Files: storage/sources/<slug>/book.pdf, pages.jsonl ({"page": n, "text": ...}); storage/sources/catalog.json"""
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "storage" / "sources"
UA = {"User-Agent": "StoryForge-research/1.0"}

# slug: (archive.org identifier, author, title, year, episodes)
CATALOG = {
    "sewell-forgotten-empire": ("Vijayanagar_201606", "Robert Sewell", "A Forgotten Empire (Vijayanagar), with the "
                                "chronicles of Paes and Nuniz", 1900, [1]),
    "majumdar-hcip6-delhi-sultanate": ("hcip-6-delhi-sultanate-ed.-r.-c.-majumdar", "R. C. Majumdar (ed.)",
                                       "The History and Culture of the Indian People, Vol. 6: The Delhi Sultanate", 1960, [1, 4]),
    "gait-history-of-assam": ("historyofassam00gait", "Edward Gait", "A History of Assam", 1906, [2]),
    "bhuyan-lachit": ("in.gov.ignca.5258", "S. K. Bhuyan", "Lachit Barphukan and His Times", 1947, [2]),
    "barua-ahom-buranji": ("dli.csl.7850", "Golap Chandra Barua (tr.)", "Ahom-Buranji, from the earliest time to the end "
                           "of Ahom rule", 1930, [2]),
    "sastri-colas-2-1": ("in.ernet.dli.2015.514401", "K. A. Nilakanta Sastri", "The Colas, Vol. 2, Part 1", 1937, [3]),
    "majumdar-suvarnadvipa-1": ("in.ernet.dli.2015.532597", "R. C. Majumdar", "Suvarnadvipa, Part 1 (political history)",
                                1937, [3]),
    "saletore-tuluva": ("in.ernet.dli.2015.511392", "B. A. Saletore", "Ancient Karnataka, Vol. 1: History of Tuluva", 1936,
                        [4]),
    "sankalia-nalanda": ("in.ernet.dli.2015.283828", "H. D. Sankalia", "The University of Nalanda", 1934, [5]),
    "beal-siyuki-2": ("siyukibuddhistre02hsuoft", "Xuanzang, tr. Samuel Beal", "Si-yu-ki: Buddhist Records of the "
                      "Western World, Vol. 2", 1884, [5]),
    "beal-life-hiuen-tsiang": ("in.ernet.dli.2015.215807", "Hui Li, tr. Samuel Beal", "The Life of Hiuen-Tsiang", 1914,
                               [5]),
    "menon-history-travancore": ("ahistorytravanc00menogoog", "P. Shungoonny Menon", "A History of Travancore from the "
                                 "Earliest Times", 1878, [6]),
    "smith-early-history": ("earlyhistoryofin00smit_1", "Vincent A. Smith", "The Early History of India", 1908, [7]),
    "shamasastry-arthasastra": ("dli.ernet.237269", "Kautilya, tr. R. Shamasastry", "Kautilya's Arthasastra", 1915, [7]),
    "mccrindle-megasthenes": ("AncientIndiaAsDescribedByMegasthenesAndArrian", "J. W. McCrindle (tr.)",
                              "Ancient India as Described by Megasthenes and Arrian", 1877, [7]),
    "majumdar-hcip2-imperial-unity": ("dli.ernet.544243", "R. C. Majumdar (ed.)", "The History and Culture of the Indian "
                                      "People, Vol. 2: The Age of Imperial Unity", 1951, [7]),
    # the 1823 scan (india.history.resource.41043) has no usable text, even in archive.org's OCR: 1832 edition, vol. 1
    "malcolm-central-india": ("memoirofcentrali01malc", "John Malcolm", "A Memoir of Central India, Vol. 1 (3rd ed.)",
                              1832, [9]),
    # Roopkund has no historian's book: the open-access genetics study (Nature Communications, CC BY 4.0)
    "harney-roopkund-2019": ("https://www.nature.com/articles/s41467-019-11357-9.pdf", "Éadaoin Harney et al.",
                             "Ancient DNA from the skeletons of Roopkund Lake reveals Mediterranean migrants in India "
                             "(Nature Communications 10, 3670)", 2019, [8]),
    "duff-mahrattas-2": ("india.history.resource.35433", "James Grant Duff", "A History of the Mahrattas, Vol. 2", 1826,
                         [9, 10]),
    "shejwalkar-panipat": ("in.gov.ignca.35187", "T. S. Shejwalkar", "Panipat: 1761", 1946, [10]),
    "sarkar-fall-mughal-2": ("in.ernet.dli.2015.69726", "Jadunath Sarkar", "Fall of the Mughal Empire, Vol. 2", 1934, [10]),
}


def _get(url: str, dest: Path = None, timeout: int = 600, tries: int = 4):
    """GET with retries (archive.org dropped connections mid-download: SSL EOF / reset by peer, 2026-11-21)."""
    for attempt in range(tries):
        try:
            return _get_once(url, dest, timeout)
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(15 * (attempt + 1))


def _get_once(url: str, dest: Path = None, timeout: int = 600):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if dest is None:
            return r.read()
        tmp = dest.with_suffix(dest.suffix + ".part")
        with tmp.open("wb") as f:
            while True:
                block = r.read(1 << 20)
                if not block:
                    break
                f.write(block)
        tmp.replace(dest)


def pick_pdf(meta: dict) -> str:
    """The item's main PDF (not a restricted/encrypted lending copy)."""
    if meta.get("metadata", {}).get("access-restricted-item") in ("true", True):
        return ""
    pdfs = [f for f in meta.get("files", []) if f.get("name", "").lower().endswith(".pdf")
            and "_encrypted" not in f["name"] and f.get("private") != "true"]
    pdfs.sort(key=lambda f: ("text" in f.get("format", "").lower(), -int(f.get("size") or 0)), reverse=True)
    return pdfs[0]["name"] if pdfs else ""


def pages(pdf: Path) -> list:
    out = subprocess.run(["pdftotext", "-enc", "UTF-8", str(pdf), "-"], capture_output=True, timeout=900).stdout
    return [{"page": n, "text": " ".join(t.split())} for n, t in enumerate(out.decode("utf-8", "replace").split("\f"), 1)]


def ocr_pages(ident: str, meta: dict) -> list:
    """archive.org's own OCR, page by page: <name>_hocr_searchtext.txt.gz split by <name>_hocr_pageindex.json.gz,
    with the book's printed page numbers from <name>_page_numbers.json when present."""
    import gzip
    names = {f["name"] for f in meta.get("files", [])}
    base = next((n[:-len("_hocr_searchtext.txt.gz")] for n in names if n.endswith("_hocr_searchtext.txt.gz")), "")
    if not base or f"{base}_hocr_pageindex.json.gz" not in names:
        return []
    dl = lambda n: _get(f"https://archive.org/download/{ident}/{urllib.parse.quote(n)}", timeout=600)
    text = gzip.decompress(dl(f"{base}_hocr_searchtext.txt.gz")).decode("utf-8", "replace")
    index = json.loads(gzip.decompress(dl(f"{base}_hocr_pageindex.json.gz")))
    printed = {}
    if f"{base}_page_numbers.json" in names:
        for row in json.loads(dl(f"{base}_page_numbers.json")).get("pages", []):
            if row.get("pageNumber"):
                printed[int(row["leafNum"])] = str(row["pageNumber"])
    out = []
    for leaf, row in enumerate(index):
        a, b = int(row[0]), int(row[1])
        out.append({"page": leaf + 1, "printed": printed.get(leaf + 1) or printed.get(leaf, ""),
                    "text": " ".join(text[a:b].split())})
    return out


def fetch(slug: str, entry: tuple) -> dict:
    ident, author, title, year, eps = entry
    d = ROOT / slug
    d.mkdir(parents=True, exist_ok=True)
    direct = ident.startswith("http")
    rec = {"slug": slug, "identifier": ident, "author": author, "title": title, "year": year, "episodes": eps,
           "url": ident if direct else f"https://archive.org/details/{ident}"}
    if (d / "pages.jsonl").exists() and (d / "info.json").exists():
        info = json.loads((d / "info.json").read_text())
        if info.get("status") == "ok" and info.get("words", 0) > 60 * max(1, info.get("pages", 1)):
            rec.update(info)
            return rec
    if direct:  # an open-access paper: the PDF itself
        if not (d / "book.pdf").exists():
            _get(ident, d / "book.pdf")
        pg = pages(d / "book.pdf")
        words = sum(len(p["text"].split()) for p in pg)
        with (d / "pages.jsonl").open("w", encoding="utf-8") as f:
            for p in pg:
                f.write(json.dumps(p, ensure_ascii=False) + "\n")
        rec.update(status="ok" if words > 2000 else "no text layer (scan only)", pdf="book.pdf", pages=len(pg), words=words)
        (d / "info.json").write_text(json.dumps({k: rec[k] for k in ("status", "pdf", "pages", "words")}))
        return rec
    meta = json.loads(_get(f"https://archive.org/metadata/{ident}", timeout=60))
    name = pick_pdf(meta)
    if not name:
        rec["status"] = "no free PDF"
        return rec
    if not (d / "book.pdf").exists():
        _get(f"https://archive.org/download/{ident}/{urllib.parse.quote(name)}", d / "book.pdf")
    pg = pages(d / "book.pdf")
    words = sum(len(p["text"].split()) for p in pg)
    if words < max(5000, 80 * len(pg)):  # a scan without (or with a thin) text layer: archive.org's OCR of it
        pg = ocr_pages(ident, meta) or pg
        words = sum(len(p["text"].split()) for p in pg)
        rec["text_from"] = "archive.org OCR"
    with (d / "pages.jsonl").open("w", encoding="utf-8") as f:
        for p in pg:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    rec.update(status="ok" if words > max(5000, 60 * len(pg)) else "no text layer (scan only)", pdf=name, pages=len(pg),
               words=words)
    (d / "info.json").write_text(json.dumps({k: rec[k] for k in ("status", "pdf", "pages", "words")}))
    return rec


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    cat_path = ROOT / "catalog.json"
    catalog = json.loads(cat_path.read_text()) if cat_path.exists() else {}
    for slug, entry in CATALOG.items():
        try:
            catalog[slug] = fetch(slug, entry)
        except Exception as e:
            catalog[slug] = {"slug": slug, "identifier": entry[0], "status": f"error: {type(e).__name__}: {str(e)[:160]}"}
        print(f"{slug}: {catalog[slug].get('status')} {catalog[slug].get('pages', '')}p {catalog[slug].get('words', '')}w",
              flush=True)
        cat_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=1))
        time.sleep(2)


if __name__ == "__main__":
    sys.exit(main())
