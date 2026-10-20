"""Build StoryForge's scene sound-effects library from Wikimedia Commons (owner request 2026-10-20).

For every services/sfx tag: search Commons audio files, keep only licences that allow use in monetised videos without
share-alike (CC0, public domain, CC BY — the BY credit line is recorded and added to video descriptions), download,
trim to <= 30 s, loudness-normalise, then VERIFY the content with a zero-shot audio classifier (LAION CLAP): the file
must actually sound like its tag, because Commons titles are often misleading. Best <= PER_TAG files per tag go to
media/sfx_library/<tag>/<slug>.wav with a .wav.json sidecar {license, artist, source, title, attribution, clap}.

Run (CPU, ~12 threads) in env studio/runtime/envs/lipsync-v001 (torch + transformers + librosa):
  sfx_collect.py [--tags fire,rain] [--per-tag 4] [--dry-run]
Idempotent: files already in the library (same Commons page) are skipped. Never overwrites.
"""
import argparse, html, json, os, re, subprocess, sys, time, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "media" / "sfx_library"
RAW = LIB / "_downloads"
FFMPEG = str(Path.home() / "studio/bin/ffmpeg")
UA = "StoryForge-SFX-Collector/1.0 (https://storyforge.driftquant.com; sound-effects library builder)"
API = "https://commons.wikimedia.org/w/api.php"

# tag -> (Commons search queries, CLAP description)
TAGS = {
    "wind": (["wind howling", "strong wind", "wind ambience", "desert wind"], "strong wind blowing and howling"),
    "fire": (["crackling fire", "campfire", "bonfire", "fireplace crackling"], "a crackling fire burning"),
    "rain": (["rain ambience", "heavy rain", "rain on roof", "rainfall"], "heavy rain falling"),
    "thunder": (["thunder", "thunderclap", "thunderstorm"], "a loud thunderclap rumbling"),
    "rumble": (["earthquake rumble", "deep rumble", "rumbling"], "a deep low earth rumble"),
    "river": (["river stream", "flowing water stream", "creek water", "brook"], "a flowing river stream"),
    "ocean": (["ocean waves", "sea waves beach", "surf waves"], "ocean waves crashing on a beach"),
    "birds": (["birds singing", "birdsong morning", "dawn chorus"], "birds chirping and singing"),
    "night": (["crickets night", "night insects", "cicadas night"], "crickets chirping at night"),
    "bells": (["temple bell", "bell ringing", "church bells", "hand bell"], "a bell ringing"),
    "conch": (["conch shell", "shankha", "conch blowing"], "a conch shell horn being blown"),
    "drums": (["dhol", "drum beat", "tabla", "war drums"], "drums beating"),
    "crowd": (["crowd murmur", "market crowd", "crowd ambience"], "a murmuring crowd of people"),
    "battle": (["sword clash", "swords fight", "metal clash"], "swords clashing in a fight"),
    "roar": (["lion roar", "tiger roar", "monster roar", "roar"], "a beast roaring"),
    "footsteps": (["footsteps", "walking footsteps", "footsteps gravel"], "footsteps walking"),
    "hooves": (["horse hooves", "horse galloping", "horse trotting"], "horses galloping hooves"),
}
def license_ok(lic: str) -> bool:
    """CC0 / public domain / CC BY (any version). No share-alike, non-commercial or no-derivatives licences."""
    l = lic.lower().strip()
    if l in ("cc0", "cc-zero", "cc zero") or l.startswith(("public domain", "pd")) or "cc0" in l:
        return True
    return bool(re.fullmatch(r"cc[ -]by([ -]\d(\.\d)?)?", l))


def api(params: dict) -> dict:
    url = API + "?" + urllib.parse.urlencode({**params, "format": "json"})
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def strip(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def candidates(query: str, limit: int = 20) -> list:
    data = api({"action": "query", "generator": "search", "gsrsearch": f"{query} filetype:audio", "gsrnamespace": 6,
                "gsrlimit": limit, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata"})
    out = []
    for page in (data.get("query") or {}).get("pages", {}).values():
        ii = (page.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata") or {}
        lic = strip((meta.get("LicenseShortName") or {}).get("value"))
        if not ii.get("mime", "").startswith(("audio/", "application/ogg")) or ii.get("size", 0) > 25e6:
            continue
        if not license_ok(lic):
            continue
        artist = strip((meta.get("Artist") or {}).get("value"))[:120]
        title = page["title"].removeprefix("File:")
        out.append({"pageid": page["pageid"], "title": title, "url": ii["url"], "license": lic, "artist": artist,
                    "source": ii.get("descriptionurl") or f"https://commons.wikimedia.org/?curid={page['pageid']}",
                    "license_url": strip((meta.get("LicenseUrl") or {}).get("value"))})
    return out


def prepare(src: Path, dst: Path) -> bool:
    """<= 30 s from 0.5 s in, mono 44.1 kHz, loudness-normalised; False when it is (near) silent or too short."""
    r = subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", "0.5", "-i", str(src), "-t", "30", "-ac", "1", "-ar", "44100",
                        "-af", "loudnorm=I=-20:TP=-2:LRA=11", str(dst)], capture_output=True)
    if r.returncode or not dst.exists():
        return False
    import soundfile as sf
    import numpy as np
    x, sr = sf.read(str(dst))
    if len(x) < sr * 2 or np.sqrt(np.mean(x ** 2)) < 0.003:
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
        _CLAP = (ClapModel.from_pretrained(name).eval(), ClapProcessor.from_pretrained(name))
    model, proc = _CLAP
    y, _ = librosa.load(str(path), sr=48000, mono=True, duration=10.0)
    texts = [f"the sound of {d}" for _, d in TAGS.values()]
    inputs = proc(text=texts, audios=[y], sampling_rate=48000, return_tensors="pt", padding=True)
    with torch.no_grad():
        probs = model(**inputs).logits_per_audio.softmax(-1)[0].tolist()
    return dict(zip(TAGS, probs))


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", Path(s).stem.lower()).strip("-")[:50] or "sound"


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--tags", default=",".join(TAGS)); a.add_argument("--per-tag", type=int, default=4)
    a.add_argument("--min-prob", type=float, default=0.30); a.add_argument("--dry-run", action="store_true")
    a = a.parse_args()
    os.environ.setdefault("HF_HOME", str(Path.home() / "studio/models/sfx/hf"))
    import torch
    torch.set_num_threads(int(os.environ.get("SFX_THREADS", "12")))
    RAW.mkdir(parents=True, exist_ok=True)
    report = {}
    for tag in [t for t in a.tags.split(",") if t in TAGS]:
        queries, _ = TAGS[tag]
        d = LIB / tag
        d.mkdir(parents=True, exist_ok=True)
        have = {json.loads(p.read_text()).get("pageid") for p in d.glob("*.json")}
        if len(have) >= a.per_tag:
            report[tag] = {"kept": len(have), "note": "already complete"}
            continue
        seen, scored = set(have), []
        for q in queries:
            try:
                cands = candidates(q)
            except Exception as e:
                print(f"[{tag}] search '{q}' failed: {e}", flush=True)
                continue
            time.sleep(1.0)  # polite to the Commons API
            for c in cands:
                if c["pageid"] in seen:
                    continue
                seen.add(c["pageid"])
                raw = RAW / f"{c['pageid']}{Path(urllib.parse.urlparse(c['url']).path).suffix}"
                try:
                    if not raw.exists():
                        req = urllib.request.Request(c["url"], headers={"User-Agent": UA})
                        with urllib.request.urlopen(req, timeout=120) as r:
                            raw.write_bytes(r.read())
                        time.sleep(0.5)
                    wav = RAW / f"{c['pageid']}.wav"
                    if not wav.exists() and not prepare(raw, wav):
                        continue
                    probs = clap_scores(wav)
                except Exception as e:
                    print(f"[{tag}] {c['title'][:50]}: {str(e)[:120]}", flush=True)
                    continue
                rank = sorted(probs, key=probs.get, reverse=True).index(tag)
                ok = probs[tag] >= a.min_prob and rank <= 1
                print(f"[{tag}] {'KEEP' if ok else 'drop'} p={probs[tag]:.2f} rank={rank + 1} {c['license']:<10} {c['title'][:60]}", flush=True)
                if ok:
                    scored.append((probs[tag], c, wav))
        scored.sort(key=lambda t: -t[0])
        kept = 0
        for p, c, wav in scored[:max(0, a.per_tag - len(have))]:
            dst = d / f"{slug(c['title'])}-{c['pageid']}.wav"
            if dst.exists():
                continue
            needs_credit = "by" in c["license"].lower() and "cc0" not in c["license"].lower()
            meta = {**c, "tag": tag, "clap": round(p, 3), "collected_at": time.strftime("%Y-%m-%d"),
                    "attribution": (f'Sound "{c["title"]}" by {c["artist"] or "unknown"}, {c["license"]}, via Wikimedia Commons'
                                    if needs_credit else "")}
            if not a.dry_run:
                dst.write_bytes(wav.read_bytes())
                Path(f"{dst}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
            kept += 1
        report[tag] = {"kept": kept + len(have), "candidates_passing": len(scored)}
        print(f"== {tag}: {report[tag]}", flush=True)
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
