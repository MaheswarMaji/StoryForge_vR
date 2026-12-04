"""Where a story sits in its book, and its authentic lines (2026-11-28, owner: "each story should get its identity
from the source, like Raja Ambarish & Rishi Durvasa from the ninth skandha and x adhyay of the Bhagwat Mahapuran,
with its quotes or hook line").

Everything here is deterministic, read from the OCR text, so no model can make up a chapter number or a quote:
- book_structure(pages): division (स्कन्ध / काण्ड / पर्व) and chapter (अध्याय / सर्ग) of every page, from the
  chapter headings ("नवाँ अध्याय") and the running page headers ("+ नवम स्कन्ध *"), which OCR often garbles;
- story_text(pages, a, b): the story's own pages with OCR junk lines removed (decorative borders);
- verse_line(pages, page, verse): the sentence a "॥ n ॥" verse number closes, copied verbatim;
- source_ref / source_label: the identity string a story carries ("श्रीमद्भागवत महापुराण · नवम स्कन्ध · अध्याय 4–5").
"""
import re
from difflib import SequenceMatcher

_HI_ORDINALS = [
    "पहला", "दूसरा", "तीसरा", "चौथा", "पाँचवाँ", "छठा", "सातवाँ", "आठवाँ", "नवाँ", "दसवाँ",
    "ग्यारहवाँ", "बारहवाँ", "तेरहवाँ", "चौदहवाँ", "पंद्रहवाँ", "सोलहवाँ", "सत्रहवाँ", "अठारहवाँ", "उन्नीसवाँ", "बीसवाँ",
    "इक्कीसवाँ", "बाईसवाँ", "तेईसवाँ", "चौबीसवाँ", "पच्चीसवाँ", "छब्बीसवाँ", "सत्ताईसवाँ", "अट्ठाईसवाँ", "उनतीसवाँ", "तीसवाँ",
    "इकतीसवाँ", "बत्तीसवाँ", "तैंतीसवाँ", "चौंतीसवाँ", "पैंतीसवाँ", "छत्तीसवाँ", "सैंतीसवाँ", "अड़तीसवाँ", "उनतालीसवाँ", "चालीसवाँ",
    "इकतालीसवाँ", "बयालीसवाँ", "तैंतालीसवाँ", "चौवालीसवाँ", "पैंतालीसवाँ", "छियालीसवाँ", "सैंतालीसवाँ", "अड़तालीसवाँ", "उनचासवाँ", "पचासवाँ",
    "इक्यावनवाँ", "बावनवाँ", "तिरपनवाँ", "चौवनवाँ", "पचपनवाँ", "छप्पनवाँ", "सत्तावनवाँ", "अट्ठावनवाँ", "उनसठवाँ", "साठवाँ",
    "इकसठवाँ", "बासठवाँ", "तिरसठवाँ", "चौंसठवाँ", "पैंसठवाँ", "छियासठवाँ", "सड़सठवाँ", "अड़सठवाँ", "उनहत्तरवाँ", "सत्तरवाँ",
    "इकहत्तरवाँ", "बहत्तरवाँ", "तिहत्तरवाँ", "चौहत्तरवाँ", "पचहत्तरवाँ", "छिहत्तरवाँ", "सतहत्तरवाँ", "अठहत्तरवाँ", "उन्यासीवाँ", "अस्सीवाँ",
    "इक्यासीवाँ", "बयासीवाँ", "तिरासीवाँ", "चौरासीवाँ", "पचासीवाँ", "छियासीवाँ", "सत्तासीवाँ", "अट्ठासीवाँ", "नवासीवाँ", "नब्बेवाँ",
]
_SA_ORDINALS = ["प्रथम", "द्वितीय", "तृतीय", "चतुर्थ", "पञ्चम", "षष्ठ", "सप्तम", "अष्टम", "नवम", "दशम", "एकादश", "द्वादश"]
_DIVISIONS = {"स्कन्ध": "स्कन्ध", "स्कंध": "स्कन्ध", "काण्ड": "काण्ड", "कांड": "काण्ड", "पर्व": "पर्व", "खण्ड": "खण्ड"}
_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
VERSE_RE = re.compile(r"॥\s*([०-९0-9]{1,3})\s*॥")
# running header with the chapter number: "आ० २७ ]", "अ० २३ )", "आ> ६३ ]" (Gita Press odd pages; OCR varies the "अ०")
_HDR_CHAPTER = re.compile(r"^\W{0,3}[अआ]\S{0,2}\s*([०-९]{1,2})\s*[\])|]")
# the same inside a one-line header band read whole: "४९० * श्रीमद्भागवत * [ अ० ४"
_HDR_CHAPTER_IN = re.compile(r"\[\s*[अआ]\S{0,2}\s*([०-९]{1,2})\b")


def _norm(s: str) -> str:
    """Fold the vowel signs and nasal marks OCR confuses (ो/ौ, ं/ँ, nukta, ञ्च/ंच) so spellings compare."""
    s = re.sub(r"[^ऀ-ॿ]", "", s or "")
    return (s.replace("ौ", "ो").replace("ँ", "ं").replace("़", "").replace("ञ्च", "ंच")
             .replace("ड़", "ड").replace("ट्ठ", "ट्ट"))


_HI_N = [_norm(o) for o in _HI_ORDINALS]
_SA_N = [_norm(o) for o in _SA_ORDINALS]


def _best(word: str, table) -> tuple:
    """(1-based index, similarity) of the closest ordinal; (0, 0) when nothing is close."""
    w = _norm(word)
    if not w:
        return 0, 0.0
    scores = sorted(((SequenceMatcher(None, w, t).ratio(), i + 1) for i, t in enumerate(table)), reverse=True)
    top, nxt = scores[0], scores[1]
    if top[0] - nxt[0] < 0.08 and top[0] < 0.95:  # two ordinals equally close: unreadable
        return 0, 0.0
    return top[1], top[0]


def _num(s: str) -> int:
    try:
        return int(s.translate(_DEV_DIGITS))
    except ValueError:
        return 0


def chapter_heading(line: str) -> tuple:
    """(chapter number, confidence) for a heading line such as "नवाँ अध्याय" / "अध्याय ९"; (0, 0) otherwise."""
    t = re.sub(r"[^ऀ-ॿ0-9 ]", " ", line).split()
    if not t or len(t) > 3 or not any(_norm(x) in ("अध्याय", "सर्ग") or
                                      SequenceMatcher(None, _norm(x), "अध्याय").ratio() >= 0.8 for x in t):
        return 0, 0.0
    others = [x for x in t if SequenceMatcher(None, _norm(x), "अध्याय").ratio() < 0.8 and _norm(x) != "सर्ग"]
    if len(others) != 1:
        return 0, 0.0
    w = others[0]
    if re.fullmatch(r"[०-९0-9]{1,3}", w):
        return _num(w), 1.0
    n, r = _best(w, _HI_N)
    return (n, r) if r >= 0.72 else (0, 0.0)


def _division_vote(lines) -> tuple:
    """(division number, kind, confidence) from a running header like "+ सप्तम स्कन्ध *" in the page's top lines."""
    for ln in lines:
        toks = re.sub(r"[^ऀ-ॿ ]", " ", ln.replace("-", " ")).split()
        for i, tok in enumerate(toks):
            kind = next((v for k, v in _DIVISIONS.items() if SequenceMatcher(None, _norm(tok), _norm(k)).ratio() >= 0.6
                         and _norm(tok)[:2] == _norm(k)[:2]), None)
            if kind and i > 0:
                n, r = _best(toks[i - 1], _SA_N)
                if n and r >= 0.6:
                    return n, kind, r
    return 0, "", 0.0


def book_structure(pages) -> dict:
    """{page number: {"division": int|None, "division_kind": str, "chapter": int|None, "verses": [first, last]}}.
    Division 0 is a māhātmya before the first division. Chapter headings are trusted when they continue the count
    (n = previous + 1, or 1 starting the next division); a division changes on a "पहला अध्याय" heading or when
    two running headers within 12 pages agree on the new one."""
    ordered = sorted((p for p in pages if isinstance(p, dict)), key=lambda p: p.get("page", 0))
    raw = []
    for p in ordered:
        lines = [ln for ln in (p.get("text") or "").split("\n") if ln.strip()]
        top = lines[:4]
        heading = (0, 0.0)
        for ln in lines:
            h = chapter_heading(ln)
            if h[0]:
                heading = h
                break
        verses = [_num(v) for v in VERSE_RE.findall(p.get("text") or "")]
        hdr = next((_num(m.group(1)) for m in (_HDR_CHAPTER.match(ln) or _HDR_CHAPTER_IN.search(ln) for ln in top[:3])
                    if m), 0)
        raw.append({"page": p.get("page"), "heading": heading, "vote": _division_vote(top), "hdr": hdr,
                    "mahatmya": any("माहात्म्य" in ln or "महात्म्य" in ln for ln in top),
                    "verses": [v for v in verses if 0 < v < 400]})
    out, div, kind, ch, in_mahatmya, seen_div = {}, None, "", None, False, False
    voted_at = -99  # index of the page whose header last set the division (a title page before "पहला अध्याय")
    for i, r in enumerate(raw):
        if r["mahatmya"] and not seen_div:
            in_mahatmya = True
        n, k, conf = r["vote"]
        voted = False  # this page's own header set the division (a "पहला अध्याय" here must not add one more)
        if n and conf >= 0.75 and n != div:
            later = [x["vote"][0] for x in raw[i + 1:i + 13] if x["vote"][2] >= 0.6]
            # a header only moves the division forward, and not on the first page of a division that just
            # started (garbled "एकादश" read as "द्वादश" skipped Skandha 11 at Bhagwat p. 832)
            if later.count(n) >= 1 and (div is None or n > div) and (ch is None or ch > 1 or div is None):
                div, kind, in_mahatmya, seen_div, voted, voted_at = n, k, False, True, True, i
                ch = None  # the new division's chapter is unknown until its first heading
        elif n and conf >= 0.75:
            seen_div, in_mahatmya = True, False
            kind = kind or k
        hn, hr = r["heading"]
        if hn:
            if hn == 1:
                if voted or i - voted_at <= 3:
                    pass
                elif in_mahatmya and not seen_div:
                    div = 0
                elif ch not in (None, 1) or div is None:
                    div = (div or 0) + 1  # a new division starts
                    if div > len(_SA_ORDINALS):
                        div = None  # past the last ordinal (e.g. a closing māhātmya): unknown, never invented
                ch = 1
            elif ch is None or hn == ch + 1 or (hr >= 0.9 and hn > ch) or (hr >= 0.85 and hn == ch + 2):
                ch = hn
        elif ch is not None and r["hdr"] in (ch + 1, ch + 2):
            # a chapter heading OCR could not read: the running header shows the next chapter, and the next header
            # that has a number agrees (Bhagwat 4.31 and 5.25–26 were missed this way)
            nxt = next((x["hdr"] for x in raw[i + 1:i + 7] if x["hdr"]), 0)
            if r["hdr"] <= nxt <= r["hdr"] + 2:
                ch = r["hdr"]
        vs = r["verses"]
        out[r["page"]] = {"division": div, "division_kind": kind or ("स्कन्ध" if div else ""), "chapter": ch,
                          "verses": [min(vs), max(vs)] if vs else []}
    return out


def _junk(line: str) -> bool:
    """OCR of decorative borders: rows of 1–2 letter fragments ("औ कै है औ कै"), digit/symbol runs."""
    toks = line.split()
    if not toks:
        return True
    letters = sum(1 for c in line if "ऀ" <= c <= "ॿ" or c.isalpha())
    if letters < 0.5 * len(line.replace(" ", "")):
        return True
    short = sum(1 for t in toks if len(re.sub(r"[^ऀ-ॿa-zA-Z]", "", t)) <= 2)
    return len(toks) >= 4 and short >= 0.6 * len(toks)


def clean_story_text(text: str) -> str:
    return "\n".join(ln for ln in (text or "").split("\n") if ln.strip() and not _junk(ln))


def story_text(pages, first: int, last: int, limit: int = 20000) -> str:
    """The story's own pages (first..last, clamped to a sane span), junk lines removed, with [Page n] markers."""
    if not first:
        return ""
    last = max(first, min(last or first, first + 25))
    parts = [f"[Page {p['page']}]\n{clean_story_text(p.get('text') or '')}"
             for p in sorted(pages, key=lambda p: p.get("page", 0)) if first <= p.get("page", 0) <= last]
    return "\n\n".join(parts)[:limit]


def verse_line(pages, page: int, verse: int) -> str:
    """Verbatim text of verse `verse` on `page` (from the previous ॥ n-1 ॥, or the page start, to ॥ n ॥);
    '' when that verse number is not on the page or the next one."""
    by_page = {p.get("page"): clean_story_text(p.get("text") or "") for p in pages}
    for pg in (page, page + 1):
        text = by_page.get(pg) or ""
        marks = list(VERSE_RE.finditer(text))
        for j, m in enumerate(marks):
            if _num(m.group(1)) == verse:
                start = marks[j - 1].end() if j else 0
                if not j and pg - 1 in by_page:  # the verse began on the previous page
                    prev = by_page[pg - 1]
                    pm = list(VERSE_RE.finditer(prev))
                    text_prev = prev[pm[-1].end():] if pm else ""
                    seg = (text_prev + " " + text[:m.start()]).strip()
                else:
                    seg = text[start:m.start()].strip()
                seg = re.sub(r"\s+", " ", seg)
                seg = re.sub(r"(\w)- (\w)", r"\1\2", seg)
                return f"{seg} ॥ {verse} ॥" if 8 <= len(seg) <= 600 else ""
    return ""


def dialogue_lines(text: str, n: int = 3) -> list:
    """Fallback quotes: speeches the Gita Press style opens with "…ने कहा--" / "…बोले--", verbatim to the verse end."""
    out = []
    flat = re.sub(r"\s+", " ", clean_story_text(text))
    for m in re.finditer(r"([^॥।]{0,60}(?:ने कहा|कहने लगे|बोले|उवाच)\s*[-—–]{1,2}\s*)([^॥]{12,400}?)॥\s*([०-९0-9]{1,3})\s*॥", flat):
        out.append(f"{m.group(1).strip()} {m.group(2).strip()} ॥ {_num(m.group(3))} ॥".strip())
        if len(out) >= n:
            break
    return out


def _span(structure, first: int, last: int, key: str):
    vals = [structure.get(p, {}).get(key) for p in range(first, max(first, last) + 1)]
    vals = [v for v in vals if v is not None]
    return (min(vals), max(vals)) if vals else (None, None)


def source_ref(structure, granth: str, first: int, last: int) -> dict:
    """{"granth", "division", "division_kind", "chapter_from", "chapter_to", "verse_from", "verse_to", "pages"}."""
    if not first:
        return {"granth": granth} if granth else {}
    last = max(first, last or first)
    d0, d1 = _span(structure, first, last, "division")
    c0, c1 = _span(structure, first, last, "chapter")
    kind = next((structure.get(p, {}).get("division_kind") for p in range(first, last + 1)
                 if structure.get(p, {}).get("division_kind")), "")
    v_first = (structure.get(first, {}).get("verses") or [None])[0]
    v_last = (structure.get(last, {}).get("verses") or [None, None])[-1]
    ref = {"granth": granth, "pages": [first, last]}
    if d0 is not None:
        ref.update(division=d0 if d0 == d1 else [d0, d1], division_kind=kind)
    if c0 is not None and d0 == d1:
        ref.update(chapter_from=c0, chapter_to=c1)
    if v_first and v_last and c0 == c1:
        ref.update(verse_from=v_first, verse_to=v_last)
    return ref


def source_label(ref: dict) -> str:
    """"श्रीमद्भागवत महापुराण · नवम स्कन्ध · अध्याय 4–5 · श्लोक … · PDF p. 412–418" (parts only when known)."""
    if not ref:
        return ""
    parts = [ref["granth"]] if ref.get("granth") else []
    d = ref.get("division")
    if isinstance(d, int):
        parts.append("माहात्म्य" if d == 0 else
                     f"{_SA_ORDINALS[d - 1]} {ref.get('division_kind') or 'स्कन्ध'}" if 0 < d <= 12 else f"{ref.get('division_kind')} {d}")
    c0, c1 = ref.get("chapter_from"), ref.get("chapter_to")
    if c0:
        parts.append(f"अध्याय {c0}" if c0 == c1 else f"अध्याय {c0}–{c1}")
    if ref.get("verse_from") and ref.get("verse_to"):
        parts.append(f"श्लोक {ref['verse_from']}–{ref['verse_to']}")
    pg = ref.get("pages") or []
    if len(pg) == 2:
        # PDF page numbers (the printed ones differ by a few) — for finding the passage, not for narration
        parts.append(f"PDF p. {pg[0]}" if pg[0] == pg[1] else f"PDF p. {pg[0]}–{pg[1]}")
    return " · ".join(parts)


def viewer_label(ref: dict) -> str:
    """What viewers see (owner 2026-12-04: "mention skandha and adhyay to keep it authentic"):
    "श्रीमद्भागवत महापुराण · प्रथम स्कन्ध · अध्याय 10–11" — no verses, no PDF pages."""
    if not ref or not isinstance(ref.get("division"), int):
        return ""
    return source_label({k: ref.get(k) for k in ("granth", "division", "division_kind", "chapter_from", "chapter_to")})


def title_tag(ref: dict) -> str:
    """Short form for a title: "स्कन्ध 1 · अध्याय 10–11" ("माहात्म्य · अध्याय 2" for the Māhātmya)."""
    if not ref or not isinstance(ref.get("division"), int):
        return ""
    d, c0, c1 = ref["division"], ref.get("chapter_from"), ref.get("chapter_to")
    head = "माहात्म्य" if d == 0 else f"{ref.get('division_kind') or 'स्कन्ध'} {d}"
    if not c0:
        return head
    return f"{head} · अध्याय {c0}" if c0 == c1 or not c1 else f"{head} · अध्याय {c0}–{c1}"


def spoken_source(ref: dict) -> str:
    """For the narrator: "श्रीमद्भागवत महापुराण के प्रथम स्कन्ध के अध्याय 10 और 11" ('' when skandha/adhyay unknown)."""
    if not ref or not isinstance(ref.get("division"), int) or not ref.get("chapter_from"):
        return ""
    d, c0, c1 = ref["division"], ref["chapter_from"], ref.get("chapter_to") or ref["chapter_from"]
    granth = ref.get("granth") or "श्रीमद्भागवत महापुराण"
    part = "माहात्म्य" if d == 0 else f"{_SA_ORDINALS[d - 1]} {ref.get('division_kind') or 'स्कन्ध'}" if 0 < d <= 12 else ""
    ch = f"अध्याय {c0}" if c0 == c1 else f"अध्याय {c0} और {c1}" if c1 == c0 + 1 else f"अध्याय {c0} से {c1}"
    return f"{granth} के {part} के {ch}" if part else ""


def mentions_source(text: str, ref: dict) -> bool:
    """The narration names the skandha (or Māhātmya) and the adhyay."""
    t = str(text or "")
    d = (ref or {}).get("division")
    part_ok = ("माहात्म्य" in t) if d == 0 else (("स्कन्ध" in t or "स्कंध" in t) and
                                                  (0 < int(d or 0) <= 12 and _SA_ORDINALS[int(d) - 1] in t or str(d) in t))
    return part_ok and "अध्याय" in t


def window_context(structure, first: int, last: int) -> str:
    """One line telling the story-finder where this part of the book is."""
    lab = source_label({k: v for k, v in source_ref(structure, "", first, last).items() if k not in ("verse_from", "verse_to")})
    return lab
