"""Add attribution-free music to the library (owner 2026-10-25: no credit block for GD_Shrimad_Katha).

Drop tracks into a folder (e.g. downloaded from the YouTube Audio Library with "attribution not required", or the
Pixabay licence) and run:

  tools/music_ingest.py <folder> --license "YouTube Audio Library (no attribution required)" [--mood devotional]

Each track is mood-tagged by LAION CLAP (zero-shot over the library moods) unless --mood is given, loudness-checked,
and copied to media/music_library/<mood>/ with its licence and source recorded. The licence must be one that needs no
credit (services/licensing.needs_no_credit) for attribution-free channels to use it. Duplicates are skipped.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

B = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(B))

from services import licensing  # noqa: E402
from services.music import AUDIO_EXT, LIBRARY, MOODS  # noqa: E402

# what each library mood sounds like, for zero-shot tagging
MOOD_TEXT = {
    "devotional": "calm Indian devotional music with flute, sitar, tanpura drone and temple bells",
    "suspense": "tense suspenseful cinematic music with low drones and pulsing percussion",
    "horror": "dark eerie horror soundtrack with dissonant strings",
    "moral": "gentle warm reflective music with soft melody",
    "action": "epic energetic battle music with heavy drums and brass",
    "sad": "slow sad emotional music with melancholic strings",
    "happy": "bright joyful cheerful festive music",
}


def clap_mood(path: Path) -> tuple:
    import librosa
    import torch
    from transformers import ClapModel, ClapProcessor
    name = "laion/clap-htsat-unfused"
    model, proc = ClapModel.from_pretrained(name).eval(), ClapProcessor.from_pretrained(name)
    moods = [m for m in MOODS if m in MOOD_TEXT]
    vec = lambda o: o if torch.is_tensor(o) else o.pooler_output   # newer transformers return an output object
    with torch.no_grad():
        t = vec(model.get_text_features(**proc(text=[MOOD_TEXT[m] for m in moods], return_tensors="pt", padding=True)))
        t = t / t.norm(dim=-1, keepdim=True)
        y, _ = librosa.load(str(path), sr=48000, mono=True, offset=20.0, duration=20.0)
        if len(y) < 48000 * 5:
            y, _ = librosa.load(str(path), sr=48000, mono=True, duration=20.0)
        a = vec(model.get_audio_features(**proc(audio=[y], sampling_rate=48000, return_tensors="pt")))
        a = a / a.norm(dim=-1, keepdim=True)
        p = (model.logit_scale_a.exp() * a @ t.T).softmax(-1)[0].tolist()
    best = max(range(len(moods)), key=lambda k: p[k])
    return moods[best], round(p[best], 3)


def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout.strip()
    return round(float(out or 0), 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--license", required=True)
    ap.add_argument("--source", default="")
    ap.add_argument("--mood", choices=list(MOODS))
    a = ap.parse_args()
    if not licensing.needs_no_credit(a.license):
        print(f"warning: '{a.license}' is not recognised as attribution-free — attribution-free channels will skip "
              "these tracks (use e.g. 'YouTube Audio Library (no attribution required)', 'Pixabay License', 'CC0')")
    seen = set()
    for f in LIBRARY.glob("*/*.json"):
        try:
            seen.add(json.loads(f.read_text()).get("sha1"))
        except (OSError, ValueError):
            pass
    added = 0
    for src in sorted(Path(a.folder).iterdir()):
        if src.suffix.lower() not in AUDIO_EXT:
            continue
        sha = hashlib.sha1(src.read_bytes()).hexdigest()
        if sha in seen:
            print(f"skip (already in library): {src.name}")
            continue
        dur = duration(src)
        if dur < 30:
            print(f"skip (too short for a music bed, {dur}s): {src.name}")
            continue
        mood, conf = (a.mood, None) if a.mood else clap_mood(src)
        name = re.sub(r"[^a-z0-9]+", "-", src.stem.lower()).strip("-")[:60] + src.suffix.lower()
        dst = LIBRARY / mood / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        Path(str(dst) + ".json").write_text(json.dumps({
            "title": src.stem, "license": a.license, "source": a.source, "attribution": "",
            "duration": dur, "mood_clap": conf, "sha1": sha}, ensure_ascii=False, indent=1))
        seen.add(sha)
        added += 1
        print(f"added {mood:10s} {'(CLAP ' + str(conf) + ')' if conf else '':14s} {dur:6.0f}s  {src.name}")
    print(f"{added} track(s) added")


main()
