"""Build StoryForge's scene sound-effects library (owner requests 2026-10-20: "build the repository of sounds",
"get all possible sounds").

Vocabulary: backend/services/sfx_catalog.py (81 tags: weather, water, landscapes, birds & animals, people, devotional &
instruments, battle, divine/magic, village, city/news). Sources, all usable in monetised videos without share-alike:
  * Wikimedia Commons  — CC0 / public domain / CC BY (BY credit recorded, added to video descriptions)
  * kenney.nl packs    — CC0 one-shots (RPG audio, impacts), sorted into tags by the classifier
  * Freesound          — CC0 / CC BY previews, only when FREESOUND_API_KEY is set (free key: freesound.org/apiv2/apply)
Every candidate is trimmed (<= 30 s ambience, <= 8 s one-shot), loudness-normalised and VERIFIED by a zero-shot audio
classifier (LAION CLAP) against all tag descriptions: it must rank its tag in the top 2 with enough probability.
Best <= --per-tag files per tag -> media/sfx_library/<tag>/<slug>.wav + .wav.json {license, artist, source, ...}.

Run (CPU) in env studio/runtime/envs/lipsync-v001:  sfx_collect.py [--tags fire,rain] [--per-tag 5] [--sources commons,kenney,freesound]
Idempotent and resumable: known source ids are skipped, nothing is overwritten.
"""
import argparse, html, io, json, os, re, subprocess, sys, time, urllib.parse, urllib.request, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "services"))
from sfx_catalog import CATALOG, KENNEY_PACKS, KENNEY_RULES, ONESHOT  # noqa: E402  (pure data module)

LIB = ROOT / "media" / "sfx_library"
KENNEY_MAX = 2   # per tag: leave room for real recordings
RAW = LIB / "_downloads"
FFMPEG = str(Path.home() / "studio/bin/ffmpeg")
UA = "StoryForge-SFX-Collector/1.0 (https://storyforge.driftquant.com; sound-effects library builder)"
COMMONS = "https://commons.wikimedia.org/w/api.php"
TAGS = {t: (v[2], v[3]) for t, v in CATALOG.items()}   # tag -> (search queries, CLAP description)
NOT_SFX = re.compile(r"song|music|symphon|orchestra|concerto|sonata|anthem|band\b|choir|podcast|interview|lecture|speech|remarks|press briefing|press conference|weekly address|LL-Q\d+|pronunciation|"
                     r"read by|reading|poem|librivox|chapter|episode|radio|news|pronunciation|lyrics|album|track \d|- \d\d -|"
                     r"^LL-Q|\brag\b|\(\d{4}\)|waltz|march no|opera|sermon", re.I)


def license_ok(lic: str) -> bool:
    """CC0 / public domain / CC BY (any version). No share-alike, non-commercial or no-derivatives licences."""
    l = lic.lower().strip()
    if l in ("cc0", "cc-zero", "cc zero", "creative commons 0") or l.startswith(("public domain", "pd")) or "cc0" in l:
        return True
    return bool(re.fullmatch(r"(cc[ -]by([ -]\d(\.\d)?)?|attribution( \d\.\d)?)", l))


def http(url: str, timeout=60, tries: int = 3) -> bytes:
    """GET with retries (a network outage on 2026-10-20 left whole tags without search results)."""
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception:
            if k == tries - 1:
                raise
            time.sleep(10 * (k + 1))


def strip(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


# ---------- sources ----------
def commons(query: str, limit: int = 30) -> list:
    url = COMMONS + "?" + urllib.parse.urlencode({
        "action": "query", "generator": "search", "gsrsearch": f"{query} filetype:audio", "gsrnamespace": 6,
        "gsrlimit": limit, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "format": "json"})
    data = json.loads(http(url, 30))
    out = []
    for page in (data.get("query") or {}).get("pages", {}).values():
        ii = (page.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata") or {}
        lic = strip((meta.get("LicenseShortName") or {}).get("value"))
        if not ii.get("mime", "").startswith(("audio/", "application/ogg")) or ii.get("size", 0) > 10e6 or not license_ok(lic):
            continue
        if NOT_SFX.search(page["title"]):  # music, speech, readings: never sound effects, skip before downloading
            continue
        out.append({"id": f"commons:{page['pageid']}", "title": page["title"].removeprefix("File:"), "url": ii["url"],
                    "license": lic, "artist": strip((meta.get("Artist") or {}).get("value"))[:120],
                    "source": ii.get("descriptionurl") or f"https://commons.wikimedia.org/?curid={page['pageid']}",
                    "via": "Wikimedia Commons"})
    return out


def freesound(query: str, key: str, limit: int = 15) -> list:
    flt = 'license:("Creative Commons 0" OR "Attribution") duration:[0.3 TO 120]'
    url = "https://freesound.org/apiv2/search/text/?" + urllib.parse.urlencode({
        "query": query, "filter": flt, "fields": "id,name,license,username,previews,url", "page_size": limit,
        "sort": "rating_desc", "token": key})
    data = json.loads(http(url, 30))
    out = []
    for r in data.get("results") or []:
        lic = "CC0" if "zero" in r["license"] or "/publicdomain/" in r["license"] else "CC BY"
        out.append({"id": f"freesound:{r['id']}", "title": r["name"], "url": r["previews"]["preview-hq-mp3"],
                    "license": lic, "artist": r["username"], "source": r["url"], "via": "Freesound"})
    return out


def kenney_files() -> list:
    """Extract every sound of the CC0 Kenney packs (downloaded once) as candidates."""
    out = []
    for pack in KENNEY_PACKS:
        d = RAW / f"kenney_{pack}"
        if not d.exists():
            page = http(f"https://kenney.nl/assets/{pack}").decode("utf-8", "replace")
            m = re.search(r"https://kenney\.nl/media/pages/assets/[^'\"]+\.zip", page)
            if not m:
                print(f"[kenney] no download link for {pack}", flush=True)
                continue
            with zipfile.ZipFile(io.BytesIO(http(m.group(0), 300))) as z:
                for n in z.namelist():
                    if n.lower().endswith((".ogg", ".wav", ".mp3")):
                        (d / Path(n).name).parent.mkdir(parents=True, exist_ok=True)
                        (d / Path(n).name).write_bytes(z.read(n))
            time.sleep(1)
        for f in sorted(d.glob("*")):
            out.append({"id": f"kenney:{pack}/{f.name}", "title": f"{f.stem} (Kenney {pack})", "path": str(f),
                        "license": "CC0", "artist": "Kenney (kenney.nl)", "source": f"https://kenney.nl/assets/{pack}",
                        "via": "kenney.nl"})
    return out


# ---------- processing ----------
def prepare(src: Path, dst: Path, oneshot: bool) -> bool:
    """Trimmed (one-shot <= 8 s, ambience <= 30 s from 0.5 s in), mono 44.1 kHz, loudness-normalised; False if silent/short."""
    args = [FFMPEG, "-v", "error", "-y"] + ([] if oneshot else ["-ss", "0.5"]) + ["-i", str(src), "-t", "8" if oneshot else "30",
            "-ac", "1", "-ar", "44100", "-af", ("silenceremove=start_periods=1:start_threshold=-50dB," if oneshot else "")
            + "loudnorm=I=-20:TP=-2:LRA=11", str(dst)]
    if subprocess.run(args, capture_output=True).returncode or not dst.exists():
        return False
    import numpy as np, soundfile as sf
    x, sr = sf.read(str(dst))
    if len(x) < sr * (0.3 if oneshot else 2) or np.sqrt(np.mean(x ** 2)) < 0.003:
        dst.unlink(missing_ok=True)
        return False
    return True


_CLAP = None


def clap_scores(path: Path) -> dict:
    """Zero-shot probabilities over all tag descriptions (LAION CLAP)."""
    global _CLAP
    import librosa, torch
    from transformers import ClapModel, ClapProcessor
    if _CLAP is None:
        name = "laion/clap-htsat-unfused"
        model, proc = ClapModel.from_pretrained(name).eval(), ClapProcessor.from_pretrained(name)
        with torch.no_grad():
            t = proc(text=[f"the sound of {d}" for _, d in TAGS.values()], return_tensors="pt", padding=True)
            emb = model.get_text_features(**t)
        _CLAP = (model, proc, emb / emb.norm(dim=-1, keepdim=True))
    model, proc, text_emb = _CLAP
    y, _ = librosa.load(str(path), sr=48000, mono=True, duration=10.0)
    with torch.no_grad():
        a = model.get_audio_features(**proc(audios=[y], sampling_rate=48000, return_tensors="pt"))
        a = a / a.norm(dim=-1, keepdim=True)
        probs = (model.logit_scale_a.exp() * a @ text_emb.T).softmax(-1)[0].tolist()
    return dict(zip(TAGS, probs))


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", Path(s).stem.lower()).strip("-")[:50] or "sound"


def known_ids() -> set:
    ids = set()
    for p in LIB.glob("*/*.json"):
        try:
            m = json.loads(p.read_text())
            ids.add(m.get("id") or f"commons:{m.get('pageid')}")
        except (OSError, ValueError):
            pass
    return ids


def fetch(c: dict) -> Path:
    if c.get("path"):
        return Path(c["path"])
    raw = RAW / (re.sub(r"[^A-Za-z0-9_.-]+", "_", c["id"]) + (Path(urllib.parse.urlparse(c["url"]).path).suffix or ".mp3"))
    if not raw.exists():
        raw.write_bytes(http(c["url"], 120))
        time.sleep(0.5)
    return raw


def evaluate(c: dict, tag_hint: str, min_prob: float):
    """(tag, prob, wav) when the classifier confirms a tag (the hint, or — hint None — its own top tag)."""
    oneshot = tag_hint in ONESHOT if tag_hint else True
    wav = RAW / (re.sub(r"[^A-Za-z0-9_.-]+", "_", c["id"]) + ".wav")
    if not wav.exists() and not prepare(fetch(c), wav, oneshot):
        return None
    probs = clap_scores(wav)
    order = sorted(probs, key=probs.get, reverse=True)
    tag = tag_hint or order[0]
    if probs[tag] >= min_prob and order.index(tag) <= 1:
        return tag, probs[tag], wav
    return None


def store(tag: str, prob: float, c: dict, wav: Path, dry: bool) -> bool:
    d = LIB / tag
    d.mkdir(parents=True, exist_ok=True)
    dst = d / f"{slug(c['title'])}-{re.sub(r'[^a-z0-9]+', '', c['id'].lower())[-12:]}.wav"
    if dst.exists():
        return False
    by = "by" in c["license"].lower() and "cc0" not in c["license"].lower()
    meta = {k: v for k, v in c.items() if k != "path"} | {"tag": tag, "clap": round(prob, 3),
            "collected_at": time.strftime("%Y-%m-%d"),
            "attribution": f'Sound "{c["title"]}" by {c["artist"] or "unknown"}, {c["license"]}, via {c["via"]}' if by else ""}
    if not dry:
        dst.write_bytes(wav.read_bytes())
        Path(f"{dst}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    return True


def count(tag: str) -> int:
    return len(list((LIB / tag).glob("*.json"))) if (LIB / tag).exists() else 0


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--tags", default=",".join(TAGS)); a.add_argument("--per-tag", type=int, default=5)
    a.add_argument("--min-prob", type=float, default=0.20); a.add_argument("--sources", default="kenney,commons,freesound")
    a.add_argument("--dry-run", action="store_true")
    a = a.parse_args()
    os.environ.setdefault("HF_HOME", str(Path.home() / "studio/models/sfx/hf"))
    import torch
    torch.set_num_threads(int(os.environ.get("SFX_THREADS", "12")))
    RAW.mkdir(parents=True, exist_ok=True)
    tags = [t for t in a.tags.split(",") if t in TAGS]
    sources = a.sources.split(",")
    seen = known_ids()

    if "kenney" in sources:  # CC0 one-shot packs: the file name decides the tag, the classifier must not disagree
        for c in kenney_files():
            name = Path(c["path"]).stem
            tag = next((t for pat, t in KENNEY_RULES if re.search(pat, name)), None)
            if c["id"] in seen or tag not in tags or count(tag) >= min(a.per_tag, KENNEY_MAX):
                continue
            seen.add(c["id"])
            try:
                wav = RAW / (re.sub(r"[^A-Za-z0-9_.-]+", "_", c["id"]) + ".wav")
                if not wav.exists() and not prepare(Path(c["path"]), wav, True):
                    continue
                probs = clap_scores(wav)
            except Exception as e:
                print(f"[kenney] {name}: {str(e)[:100]}", flush=True)
                continue
            if sorted(probs, key=probs.get, reverse=True).index(tag) < 5 and store(tag, probs[tag], c, wav, a.dry_run):
                print(f"[kenney] KEEP {tag} p={probs[tag]:.2f} {name}", flush=True)

    fs_key = os.environ.get("FREESOUND_API_KEY", "")
    if not fs_key and (ROOT / ".env").exists():  # the key lives in backend/.env (never printed)
        m = re.search(r"^FREESOUND_API_KEY=(.+)$", (ROOT / ".env").read_text(), re.M)
        fs_key = m.group(1).strip().strip('"') if m else ""
    report = {}
    for tag in tags:
        queries, _ = TAGS[tag]
        scored = []
        for q in queries:
            if count(tag) + len(scored) >= a.per_tag * 2:
                break
            cands = []
            try:
                if "commons" in sources:
                    cands += commons(q)
                if "freesound" in sources and fs_key:
                    cands += freesound(q, fs_key)
            except Exception as e:
                print(f"[{tag}] search '{q}' failed: {str(e)[:120]}", flush=True)
            time.sleep(1.0)  # polite to the APIs
            for c in cands:
                if c["id"] in seen:
                    continue
                seen.add(c["id"])
                try:
                    hit = evaluate(c, tag, a.min_prob)
                except Exception as e:
                    print(f"[{tag}] {c['title'][:50]}: {str(e)[:100]}", flush=True)
                    continue
                print(f"[{tag}] {'KEEP' if hit else 'drop'} {c['license']:<12} {c['title'][:60]}", flush=True)
                if hit:
                    scored.append(hit + (c,))
        scored.sort(key=lambda h: -h[1])
        for t, p, wav, c in scored:
            if count(tag) >= a.per_tag:
                break
            store(t, p, c, wav, a.dry_run)
        report[tag] = count(tag)
        print(f"== {tag}: {report[tag]} in library ({len(scored)} new passing)", flush=True)
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
