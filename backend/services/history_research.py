"""Research for the Ages of India channel (plan: claude.ai/artifact/AtVEXQpUTidTj3XqceaHAU, section 2): every episode
is written from a FACTS SHEET drawn from historians' books (storage/sources, tools/sources_fetch.py), never from a
model's memory.

  search(query, books)   BM25 over the books' pages → the most relevant pages
  facts(episode)         the model reads those pages and lists facts, each with book + page + a short EXACT quote;
                         a fact whose quote is not on that page is dropped (no invented facts, no invented citations)

Facts sheet: story.research = {"facts": [{id, fact, when, where, who, source, page, quote}], "sources": [...],
"queries": [...], "at"}; the script writer may use only these facts (plan section 5)."""
import json
import math
import os
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "storage" / "sources"
WORD = re.compile(r"[a-zA-Zऀ-ॿ]{3,}")
STOP = set("the and for that with was were this from which have had his her their they them are not but been its "
           "into who when there also than then upon such these those after before over under him she one two all any "
           "said would could should may might shall will".split())

SLATE = [
    {"n": 1, "title": "Vijayanagara: the richest city on Earth and its six-month fall",
     "query": "Vijayanagar Talikota battle 1565 Rama Raya Krishna Deva Raya Hampi city destroyed sack", "books": [1],
     "queries": ["Harihara Bukka founding of Vijayanagar 1336 Tungabhadra origin of the city",
                 "Krishna Deva Raya reign victories Raichur administration greatness of the king",
                 "Paes description of the city size streets bazaars diamonds rubies pearls merchants wealth",
                 "Nuniz account army elephants horses revenue festival Mahanavami",
                 "Rama Raya Sadasiva arrogance Muhammadan kings league Bijapur Ahmadnagar Golkonda Bidar",
                 "battle of Talikota 1565 Rama Raya killed head army fled defeat",
                 "sack of Vijayanagar five months destroyed fire city never recovered plunder",
                 "ruins of Hampi temples Vitthala today remains"]},
    {"n": 2, "title": "Saraighat 1671: how Lachit Borphukan's river navy stopped the Mughals",
     "query": "Lachit Barphukan Saraighat Ram Singh Mughal Gauhati boats Brahmaputra 1671", "books": [2]},
    {"n": 3, "title": "Rajendra Chola's navy: the Indian empire that raided Southeast Asia",
     "query": "Rajendra Chola Kadaram Srivijaya naval expedition Gangaikondacholapuram fleet", "books": [3]},
    {"n": 4, "title": "Abbakka Chowta: the queen who fought the Portuguese for four decades",
     "query": "Abbakka queen Ullal Portuguese Mangalore Chauta Tuluva", "books": [4]},
    {"n": 5, "title": "Nalanda: the university that taught the world, and how it burned",
     "query": "Nalanda monastery university students Hiuen Tsiang library Bakhtiyar destruction", "books": [5]},
    {"n": 6, "title": "Colachel 1741: the Indian kingdom that defeated a European navy",
     "query": "Colachel Dutch Martanda Varma De Lannoy Travancore battle 1741", "books": [6]},
    {"n": 7, "title": "Chandragupta and Chanakya: how an empire was built from nothing",
     "query": "Chandragupta Maurya Chanakya Kautilya Nanda Pataliputra Seleucus Megasthenes", "books": [7]},
    {"n": 8, "title": "Roopkund: the lake of skeletons and what DNA revealed",
     "query": "Roopkund skeletons lake Himalaya DNA", "books": [8]},
    {"n": 9, "title": "Ahilyabai Holkar: the queen who rebuilt India's temples",
     "query": "Ahalya Bai Holkar Maheshwar Indore temples administration Malwa", "books": [9]},
    {"n": 10, "title": "Third Panipat 1761: the day two empires lost",
     "query": "Panipat 1761 Sadashiv Rao Bhau Ahmad Shah Abdali Durrani Vishwas Rao battle", "books": [10]},
]


def _tokens(text: str) -> list:
    return [w for w in (m.lower() for m in WORD.findall(text)) if w not in STOP]


@lru_cache(maxsize=4)
def _index(slugs: tuple) -> tuple:
    """(docs [(slug, page, text)], term frequencies per doc, document frequencies, average length)."""
    docs = []
    for slug in slugs:
        f = ROOT / slug / "pages.jsonl"
        if not f.exists():
            continue
        for line in f.open(encoding="utf-8"):
            p = json.loads(line)
            if len(p["text"]) > 200:
                docs.append((slug, p["page"], p["text"]))
                if p.get("printed"):
                    _PRINTED[(slug, p["page"])] = str(p["printed"])
    tfs = [Counter(_tokens(t)) for _, _, t in docs]
    df = Counter(w for tf in tfs for w in tf)
    avg = sum(sum(tf.values()) for tf in tfs) / max(1, len(tfs))
    return docs, tfs, df, avg


_PRINTED: dict = {}


def cite(slug: str, page: int) -> dict:
    """Where a reader checks a fact: the PDF page, the book's printed page when known, and a link to that page."""
    rec = catalog().get(slug) or {}
    url = rec.get("url") or ""
    link = f"{url}/page/n{max(0, int(page) - 1)}" if "archive.org/details/" in url else url
    return {"pdf_page": page, "printed_page": _PRINTED.get((slug, page), ""), "link": link}


def catalog() -> dict:
    p = ROOT / "catalog.json"
    return json.loads(p.read_text()) if p.exists() else {}


def books_for(episode: int) -> list:
    return sorted(s for s, r in catalog().items() if episode in (r.get("episodes") or []) and r.get("status") == "ok")


def search(query: str, slugs: list, k: int = 14) -> list:
    """BM25: [(score, slug, page, text)] best first."""
    docs, tfs, df, avg = _index(tuple(sorted(slugs)))
    n = len(docs)
    q = _tokens(query)
    out = []
    for (slug, page, text), tf in zip(docs, tfs):
        L = sum(tf.values())
        s = 0.0
        for w in q:
            if w in tf:
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf[w] * 2.2 / (tf[w] + 1.2 * (0.25 + 0.75 * L / max(1, avg)))
        if s > 0:
            out.append((s, slug, page, text))
    return sorted(out, reverse=True)[:k]


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9ऀ-ॿ]", "", str(s or "").lower())


def quote_on_page(quote: str, text: str) -> bool:
    """The quote really is on the page (OCR spacing and punctuation ignored)."""
    q = _squash(quote)
    return len(q) >= 20 and q in _squash(text)


FACTS_SYSTEM = ("You are a careful historian's research assistant. From the book pages given, list facts relevant to the "
                "episode. Use ONLY what the pages say. Every fact quotes the exact words (8-30 words, copied exactly) "
                "from the page that supports it. Mark legends and disputed points as such. Return JSON only.")


async def facts(episode: dict, per_call: int = 4) -> dict:
    """The facts sheet for one episode of SLATE."""
    from services import llm
    from models import utcnow
    slugs = books_for(episode["n"])
    queries = episode.get("queries") or [episode["query"]]
    seen, hits = set(), []
    for q in queries:  # one search per part of the story (rise, golden age, eyewitnesses, battle, aftermath, legacy)
        for h in search(q, slugs, k=4):
            if (h[1], h[2]) not in seen:
                seen.add((h[1], h[2]))
                hits.append(h)
    cat = catalog()
    found, n = [], 0
    import asyncio
    sem = asyncio.Semaphore(int(os.environ.get("RESEARCH_CONCURRENCY", "3")))  # Gemini is slow today: overlap calls

    async def one(k: int) -> tuple:
        batch = hits[k:k + per_call]
        pages = [{"source": slug, "page": page, "text": text[:3500]} for _, slug, page, text in batch]
        prompt = (f"EPISODE: {episode['title']}\n\nPAGES:\n{json.dumps(pages, ensure_ascii=False)}\n\n"
                  'Return {"facts": [{"fact": "one clear sentence", "when": "year or date if stated", "where": "", '
                  '"who": ["names"], "kind": "fact|legend|disputed", "source": "<source>", "page": <page>, '
                  '"quote": "exact words from that page"}]}')
        from services import gemini_text
        async with sem:
            try:  # Gemini Flash on its own quota path (services/gemini_text); the local model only as a fallback
                res = await gemini_text.json_call("research", FACTS_SYSTEM, prompt) or {}
            except Exception as e:
                print(f"[research] episode {episode['n']} pages {k}: Gemini unavailable ({str(e)[:120]}) — local model",
                      flush=True)
                try:
                    res = await llm.ask_json(FACTS_SYSTEM, prompt, session="history-facts", retries=1, prefer_local=True,
                                             model=os.environ.get("OLLAMA_SCRIPT_MODEL", "")) or {}
                except Exception as e2:
                    print(f"[research] episode {episode['n']} pages {k}: {str(e2)[:160]}", flush=True)
                    res = {}
        print(f"[research] episode {episode['n']} pages {k}-{k + len(batch) - 1}: "
              f"{len((res or {}).get('facts') or []) if isinstance(res, dict) else 0} facts proposed", flush=True)
        return batch, res if isinstance(res, dict) else {}

    for batch, res in await asyncio.gather(*(one(k) for k in range(0, len(hits), per_call))):
        text_of = {(s, p): t for _, s, p, t in batch}
        for row in res.get("facts") or []:
            if not isinstance(row, dict):
                continue
            key = (row.get("source"), row.get("page"))
            if key not in text_of or not quote_on_page(row.get("quote"), text_of[key]):
                continue  # unsupported: the quote is not on the page it cites
            n += 1
            found.append({"id": f"F{n}", **{k2: row.get(k2) for k2 in ("fact", "when", "where", "who", "kind",
                                                                         "source", "page", "quote")},
                          **cite(row["source"], row["page"])})
    used = sorted({f["source"] for f in found})
    return {"facts": found, "queries": queries, "pages_read": len(hits), "at": utcnow().isoformat(),
            "sources": [{"slug": s, "author": cat[s].get("author"), "title": cat[s].get("title"),
                         "year": cat[s].get("year"), "url": cat[s].get("url")} for s in used]}
