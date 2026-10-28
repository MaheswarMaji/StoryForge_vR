"""Face identity for character portraits: ArcFace (insightface buffalo_l, CPU) in the lip-sync env, one subprocess per
batch, embeddings cached by path + mtime.

Why (2026-10-26, Yayati): the whole-image look-alike check (likeness.py, DINOv2) scored King Yayati and Puru as
distinct — one portrait was a crowned bust, the other a full figure in green — yet by face they were the same man
(ArcFace 0.63) and every two-shot drew twins told apart only by costume. On the 46 standard painterly portraits ArcFace
gives distinct characters median 0.18, 95th percentile 0.47; the real look-alikes (Arjuna~Lakshmana 0.73, Lakshmi~
Parvati~Saraswati~Radha 0.61-0.65) sit above 0.55. FACE_MAX 0.50 flags them.
"""
import json
import os
import subprocess
import threading
from pathlib import Path

FACE_MAX = float(os.environ.get("FACE_LIKENESS_MAX", "0.50"))
PYTHON = os.environ.get("FACE_ID_PYTHON", "/home/siddhesh/studio/runtime/envs/lipsync-v001/bin/python")
MODELS = os.environ.get("FACE_ID_MODELS", "/home/siddhesh/studio/models/lipsync/LatentSync-1.5/auxiliary")
CACHE = Path(os.environ.get("FACE_ID_CACHE", "/home/siddhesh/apps/storyforge/storage/characters/.face_cache.json"))
_lock = threading.Lock()

_SCRIPT = r"""
import json, sys, cv2
from insightface.app import FaceAnalysis
app = FaceAnalysis(name="buffalo_l", root=sys.argv[1], providers=["CPUExecutionProvider"],
                   allowed_modules=["detection", "recognition"])
app.prepare(ctx_id=-1, det_size=(640, 640), det_thresh=0.35)
out = {}
for p in sys.argv[2:]:
    im = cv2.imread(p)
    fs = app.get(im) if im is not None else []
    f = max(fs, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])) if fs else None
    out[p] = [round(float(v), 6) for v in f.normed_embedding] if f is not None else None
print("FACE_JSON " + json.dumps(out))
"""

_SCRIPT_ALL = r"""
import json, sys, cv2
from insightface.app import FaceAnalysis
app = FaceAnalysis(name="buffalo_l", root=sys.argv[1], providers=["CPUExecutionProvider"],
                   allowed_modules=["detection", "recognition"])
app.prepare(ctx_id=-1, det_size=(960, 960), det_thresh=0.35)
out = {}
for p in sys.argv[2:]:
    im = cv2.imread(p)
    fs = app.get(im) if im is not None else []
    out[p] = [{"box": [round(float(v)) for v in f.bbox], "score": round(float(f.det_score), 3),
               "emb": [round(float(v), 6) for v in f.normed_embedding]} for f in fs]
print("FACE_JSON " + json.dumps(out))
"""


def available() -> bool:
    return Path(PYTHON).exists() and (Path(MODELS) / "models" / "buffalo_l" / "w600k_r50.onnx").exists()


def _key(p: Path) -> str:
    return f"{p.resolve()}|{p.stat().st_mtime:.0f}"


def embeddings(paths) -> dict:
    """{path: unit vector (list) or None when no face was found}. Unavailable env → {}."""
    paths = [Path(p) for p in paths if p and Path(p).is_file()]
    if not paths or not available():
        return {}
    with _lock:
        try:
            cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
        except Exception:
            cache = {}
        todo = [p for p in paths if _key(p) not in cache]
        if todo:
            r = subprocess.run([PYTHON, "-c", _SCRIPT, MODELS, *[str(p) for p in todo]], capture_output=True, text=True,
                               timeout=600, env={**os.environ, "OMP_NUM_THREADS": "8"})
            line = next((l for l in r.stdout.splitlines() if l.startswith("FACE_JSON ")), None)
            if line is None:
                raise RuntimeError(f"face id failed: {(r.stderr or r.stdout)[-300:]}")
            got = json.loads(line[len("FACE_JSON "):])
            for p in todo:
                cache[_key(p)] = got.get(str(p))
            CACHE.write_text(json.dumps(cache))
        return {str(p): cache.get(_key(p)) for p in paths}


def similarity(a, b) -> float:
    """ArcFace cosine of two portraits' faces; None when either has no detectable face."""
    e = embeddings([a, b])
    va, vb = e.get(str(Path(a))), e.get(str(Path(b)))
    if not va or not vb:
        return None
    return round(sum(x * y for x, y in zip(va, vb)), 3)


def confusable(portraits: dict, threshold: float = None, skip=()) -> list:
    """[(id_a, id_b, face similarity)] for every pair whose faces are at or above the threshold, most similar first.
    skip: pairs (frozenset) that are meant to share a face — a character and their own older self."""
    t = FACE_MAX if threshold is None else threshold
    ids = [k for k, v in portraits.items() if v and Path(v).is_file()]
    e = embeddings([portraits[k] for k in ids])
    vec = {k: e.get(str(Path(portraits[k]))) for k in ids}
    out = []
    for n, a in enumerate(ids):
        for b in ids[n + 1:]:
            if frozenset((a, b)) in skip or not vec[a] or not vec[b]:
                continue
            s = sum(x * y for x, y in zip(vec[a], vec[b]))
            if s >= t:
                out.append((a, b, round(s, 3)))
    return sorted(out, key=lambda r: -r[2])


_SCRIPT_GA = r"""
import json, sys, cv2
from insightface.app import FaceAnalysis
app = FaceAnalysis(name="buffalo_l", root=sys.argv[1], providers=["CPUExecutionProvider"],
                   allowed_modules=["detection", "genderage"])
app.prepare(ctx_id=-1, det_size=(640, 640), det_thresh=0.35)
im = cv2.imread(sys.argv[2])
fs = app.get(im) if im is not None else []
f = max(fs, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])) if fs else None
print("FACE_JSON " + json.dumps({"gender": "M" if f.gender == 1 else "F", "age": int(f.age)} if f is not None else None))
"""


def gender_age(path) -> dict:
    """{"gender": "M"/"F", "age"} of the largest face, or None. A fallback only: on painted portraits the gender is
    usually right (missed one bearded woman of three) and the age is not reliable (a 42-year-old read as 29)."""
    if not (path and Path(path).is_file() and available()):
        return None
    r = subprocess.run([PYTHON, "-c", _SCRIPT_GA, MODELS, str(path)], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "OMP_NUM_THREADS": "8"})
    line = next((l for l in r.stdout.splitlines() if l.startswith("FACE_JSON ")), None)
    return json.loads(line[len("FACE_JSON "):]) if line else None


def faces(paths) -> dict:
    """{path: [{box [x0,y0,x1,y1], score, emb}]} — every face in each image (scene stills). Not cached: stills change."""
    paths = [str(p) for p in paths if p and Path(p).is_file()]
    if not paths or not available():
        return {}
    r = subprocess.run([PYTHON, "-c", _SCRIPT_ALL, MODELS, *paths], capture_output=True, text=True, timeout=900,
                       env={**os.environ, "OMP_NUM_THREADS": "8"})
    line = next((l for l in r.stdout.splitlines() if l.startswith("FACE_JSON ")), None)
    if line is None:
        raise RuntimeError(f"face scan failed: {(r.stderr or r.stdout)[-300:]}")
    return json.loads(line[len("FACE_JSON "):])
