import asyncio
import os
import re
import shutil
import subprocess
from pathlib import Path

from db import db

MEDIA_ROOT = Path(__file__).resolve().parent.parent / "media"
PAGE_DPI = 170

# Tesseract lives in its own conda env (storyforge-ocr) so installing it did not touch the live storyforge env's
# libraries/openssl. It was missing from the API's PATH entirely — every upload failed with "No such file or
# directory: 'tesseract'" (bhagwat-puran, arthved-part-1; found 2026-11-28).
_OCR_ENV_BIN = Path("/home/siddhesh/studio/runtime/miniforge/envs/storyforge-ocr/bin/tesseract")
# full multi-script pass is ~2.5x slower than one script at the same quality (measured on Gita Press Hindi scans:
# hin+ben+eng 80 conf / 7 s per page, hin 79 conf / 2.7 s) — probe a few pages, then read the book in its own script
_FULL_LANG = "hin+ben+eng"
_SCRIPT_LANG = {"hi": "hin", "bn": "ben", "en": "eng"}
PAGE_TIMEOUT = int(os.environ.get("OCR_PAGE_TIMEOUT", "300"))
# 3 single-threaded tesseract processes: well under the 24-core burst limit RLKB's worker watches
OCR_WORKERS = max(1, int(os.environ.get("OCR_WORKERS", "3")))


def tesseract_bin() -> str:
    """Explicit TESSERACT_BIN, else tesseract on PATH, else the storyforge-ocr env; RuntimeError if none."""
    for cand in (os.environ.get("TESSERACT_BIN", ""), shutil.which("tesseract") or "", str(_OCR_ENV_BIN)):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    raise RuntimeError("tesseract is not installed — set TESSERACT_BIN or create the storyforge-ocr conda env "
                       "(conda create -n storyforge-ocr -c conda-forge tesseract)")


def _check_languages(binary: str, lang: str):
    out = subprocess.run([binary, "--list-langs"], capture_output=True, text=True, timeout=60)
    have = set((out.stdout or "").split())
    missing = [l for l in lang.split("+") if l not in have]
    if missing:
        raise RuntimeError(f"tesseract has no language data for {', '.join(missing)} ({binary})")


async def _tesseract_page(binary: str, img: Path, lang: str) -> str:
    """OCR one page image; RuntimeError (with tesseract's own message) on failure or timeout."""
    proc = await asyncio.create_subprocess_exec(
        binary, str(img), "stdout", "-l", lang,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},  # one core per worker; tesseract's OpenMP otherwise grabs many
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=PAGE_TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError(f"tesseract timed out after {PAGE_TIMEOUT}s on {img.name}")
    if proc.returncode != 0:
        raise RuntimeError(f"tesseract exit {proc.returncode} on {img.name}: "
                           f"{err.decode('utf-8', 'ignore').strip()[-300:]}")
    return out.decode("utf-8", "ignore")


async def _probe_language(binary: str, pdf_path: Path, outdir: Path, total: int) -> str:
    """Read up to 3 pages spread through the book (covers skipped) with every script and return the tesseract
    language for the dominant one; the full set when the probe is empty or unclear. OCR_LANG overrides."""
    forced = os.environ.get("OCR_LANG", "").strip()
    if forced:
        return forced
    picks = sorted({max(1, min(total, round(total * f))) for f in (0.15, 0.5, 0.85)})
    counts = {"hi": 0, "bn": 0, "en": 0}
    for pg in picks:
        stem = outdir / f"probe-{pg}"
        await asyncio.to_thread(subprocess.run, ["pdftoppm", "-png", "-r", str(PAGE_DPI), "-f", str(pg), "-l", str(pg),
                                                 str(pdf_path), str(stem)], check=True, capture_output=True)
        for img in outdir.glob(f"probe-{pg}*.png"):
            try:
                text = await _tesseract_page(binary, img, _FULL_LANG)
            finally:
                img.unlink(missing_ok=True)
            counts["hi"] += len(DEV.findall(text))
            counts["bn"] += len(BEN.findall(text))
            counts["en"] += sum(1 for c in text if c.isascii() and c.isalpha())
    letters = sum(counts.values())
    best = max(counts, key=counts.get)
    # one script clearly dominant (≥85% of letters) → read in that script alone; mixed books keep all three
    if letters >= 200 and counts[best] >= 0.85 * letters:
        return _SCRIPT_LANG[best]
    return _FULL_LANG


def disk_guard(min_free_mb: int = 600):
    """Disk is tight in this container — sweep re-renderable artifacts when free space runs low."""
    import shutil
    free_mb = shutil.disk_usage(MEDIA_ROOT).free // (1024 * 1024)
    if free_mb < min_free_mb:
        tmp = MEDIA_ROOT / "tmp"
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True, exist_ok=True)
        for stale in (MEDIA_ROOT / "books").glob("*/page-*.png"):
            stale.unlink(missing_ok=True)
        free_mb = shutil.disk_usage(MEDIA_ROOT).free // (1024 * 1024)
        if free_mb < min_free_mb:
            raise RuntimeError(f"low disk: only {free_mb}MB free after cleaning — free /app space and retry")
    return free_mb

DEV = re.compile(r"[\u0900-\u097F]")
BEN = re.compile(r"[\u0980-\u09FF]")
CHAPTER_RE = re.compile(r"^\s*(अध्याय|चैप्टर|Chapter|CHAPTER|অধ্যায়|চ্যাপ্টার)\s*[:\-\.\d]")

CLEAN_LINES = [
    re.compile(r"^\s*(page|p\.?|पृष्ठ|পৃষ্ঠা)\s*\d+\s*$", re.I),
    re.compile(r"^\s*\d{1,4}\s*$"),
    re.compile(r"^\s*[-–—_*·]{3,}\s*$"),
]


def detect_language(text: str) -> str:
    counts = {"hi": len(DEV.findall(text)), "bn": len(BEN.findall(text)), "en": 0}
    counts["en"] = sum(1 for c in text if c.isascii() and c.isalpha())
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else "en"


def clean_page_text(raw: str) -> str:
    lines = []
    for ln in raw.splitlines():
        if any(p.match(ln) for p in CLEAN_LINES):
            continue
        ln = re.sub(r"[ \t]+", " ", ln).strip()
        if ln:
            lines.append(ln)
    return "\n".join(lines)


def build_chapters(pages):
    chapters = []
    current = {"chapter_number": 1, "title": "Full Text", "pages": [], "raw_text": ""}
    for p in pages:
        heading = None
        for ln in p["text"].split("\n"):
            if CHAPTER_RE.match(ln):
                heading = ln.strip()[:120]
                break
        if heading and current["pages"]:
            chapters.append(current)
            current = {"chapter_number": len(chapters) + 1, "title": heading, "pages": [], "raw_text": ""}
        current["pages"].append(p["page"])
        current["raw_text"] += p["text"] + "\n\n"
    if current["pages"]:
        chapters.append(current)
    for ch in chapters:
        ch["raw_text"] = ch["raw_text"][:12000]
    return chapters


async def run_ocr(book_id: str, setp):
    book = await db.books.find_one({"_id": book_id})
    pdf_path = Path(book["path"]) if book.get("path") else None
    if not pdf_path or not pdf_path.is_file():
        from services import storage
        if not book.get("storage_path"):
            raise RuntimeError("book file missing")
        pdf_path = MEDIA_ROOT / "books" / book_id / "source.pdf"
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        data, _ = storage.get_object(book["storage_path"])
        pdf_path.write_bytes(data)
    outdir = pdf_path.parent
    for stale in [*outdir.glob("page-*.png"), *outdir.glob("probe-*.png")]:  # leftovers from a crashed previous run
        stale.unlink(missing_ok=True)
    disk_guard()
    binary = tesseract_bin()
    _check_languages(binary, _FULL_LANG)

    # was 150: a 977-page Bhagwat Puran would have been cut to its first 150 pages without a word
    max_pages = int(os.environ.get("OCR_MAX_PAGES", "1500"))
    chunk_size = 40  # render+OCR in bounded chunks (memory/disk safe for huge books)
    info = subprocess.run(["pdfinfo", str(pdf_path)], capture_output=True, text=True)
    total = 0
    for ln in info.stdout.splitlines():
        if ln.startswith("Pages:"):
            total = int(ln.split(":")[1].strip())
    total = min(total, max_pages)
    if total == 0:
        raise RuntimeError("PDF rendered to 0 pages — is it a valid PDF?")

    await setp(3, "Detecting the book's script")
    lang = await _probe_language(binary, pdf_path, outdir, total)
    _check_languages(binary, lang)
    print(f"[ocr] {book_id}: {total} pages, tesseract -l {lang}, {OCR_WORKERS} workers ({binary})", flush=True)

    results, failed = [], []
    sem = asyncio.Semaphore(OCR_WORKERS)

    async def _one(page_no: int, img: Path):
        async with sem:
            try:
                raw = await _tesseract_page(binary, img, lang)
            except RuntimeError as e:
                # one unreadable page must not lose a 900-page book; too many fail the job below
                failed.append(page_no)
                print(f"[ocr] {book_id} page {page_no}: {e}", flush=True)
                raw = ""
            finally:
                img.unlink(missing_ok=True)
            text = clean_page_text(raw)
            results.append({"page": page_no, "language": detect_language(text), "text": text})
            await setp(15 + int(len(results) / total * 70), f"OCR page {len(results)}/{total}")

    for start in range(1, total + 1, chunk_size):
        end = min(start + chunk_size - 1, total)
        await setp(3 + int(start / total * 15), f"Rendering pages {start}–{end}")
        await asyncio.to_thread(
            subprocess.run,
            ["pdftoppm", "-png", "-r", str(PAGE_DPI), "-f", str(start), "-l", str(end),
             str(pdf_path), str(outdir / "page")],
            check=True, capture_output=True,
        )
        chunk_images = sorted(outdir.glob("page-*.png"))
        await asyncio.gather(*(_one(start + j, img) for j, img in enumerate(chunk_images)))
    results.sort(key=lambda r: r["page"])

    if len(failed) > max(3, total // 20):
        raise RuntimeError(f"OCR failed on {len(failed)} of {total} pages (first: {sorted(failed)[:10]}) — see api.log")
    if not any(r["text"].strip() for r in results):
        raise RuntimeError(f"OCR read no text from any of {total} pages (tesseract -l {lang})")

    langs = sorted({r["language"] for r in results if r["text"].strip()})
    chapters = build_chapters(results)
    await db.books.update_one(
        {"_id": book_id},
        {"$set": {
            "status": "ocr_done", "progress": 100, "pages": results,
            "total_pages": total, "languages": langs,
            "structured": {"source_file": book["filename"], "language": ",".join(langs),
                           "total_pages": total, "chapters": chapters},
        }},
    )
    for leftover in outdir.glob("page-*.png"):
        leftover.unlink(missing_ok=True)
    return total, langs
