"""Local, deterministic look-alike measure for character portraits (DINOv2-small image embeddings, CPU).

Why not a vision-LLM: asked to list confusable portraits, the local qwen3-vl returned "all distinct" for the same
sage portrait shown twice (mirrored) and took 10 minutes (calibration 2026-10-22). DINOv2 cosine similarity on the
portraits separates them cleanly: the identical/mirrored pair scores 0.97; the standard library's real look-alikes
(teen boy ≈ father in the same cream kurta, young child ≈ young boy, Sita ≈ queen) 0.90-0.94; distinct characters
median 0.48, 95th percentile 0.79 (46 standard characters, 1,035 pairs).
"""
import os
import threading
from functools import lru_cache
from pathlib import Path

THRESHOLD = float(os.environ.get("LIKENESS_MAX", "0.88"))
_lock = threading.Lock()
_model = None


def _load():
    global _model
    with _lock:
        if _model is None:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            import torch
            from transformers import AutoModel
            torch.set_num_threads(min(8, os.cpu_count() or 8))
            _model = AutoModel.from_pretrained("facebook/dinov2-small").eval()
    return _model


@lru_cache(maxsize=512)
def _embed(path: str, mtime: float):
    import numpy as np
    import torch
    from PIL import Image, ImageOps
    im = Image.open(path)
    if im.mode in ("RGBA", "LA"):
        bg = Image.new("RGB", im.size, (128, 128, 128))
        bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").split()[3])
        im = bg
    im = ImageOps.pad(im.convert("RGB"), (224, 224), color=(128, 128, 128))
    a = (np.asarray(im) / 255.0 - np.array([0.485, 0.456, 0.406])) / np.array([0.229, 0.224, 0.225])
    with torch.no_grad():
        v = _load()(pixel_values=torch.tensor(a.transpose(2, 0, 1), dtype=torch.float32)[None]).pooler_output[0]
    return torch.nn.functional.normalize(v, dim=0)


# on disk, by path + mtime (like face_id): the asset tick is a new process every minute, so the in-memory cache was always
# empty and each 4-portrait batch re-embedded the whole library on the shared CPU — 25-90 min per batch while the GPU sat
# idle (2026-12-04). One small .npy per portrait, so the API and the tick never write the same file.
CACHE_DIR = Path(os.environ.get("LIKENESS_CACHE", "/home/siddhesh/apps/storyforge/storage/characters/.likeness_cache"))


def embed(path) -> "torch.Tensor":
    import hashlib
    import numpy as np
    import torch
    p = Path(path)
    mtime = p.stat().st_mtime
    f = CACHE_DIR / (hashlib.sha1(f"{p.resolve()}|{mtime}".encode()).hexdigest() + ".npy")
    try:
        return torch.from_numpy(np.load(f))
    except Exception:
        pass
    v = _embed(str(p), mtime)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(f".{os.getpid()}.tmp.npy")
        np.save(tmp, v.numpy())
        os.replace(tmp, f)
    except Exception:
        pass
    return v


def confusable(portraits: dict, threshold: float = None) -> list:
    """[(id_a, id_b, similarity)] for every pair of portraits at or above the threshold, most similar first.
    portraits: {character_id: image path}."""
    t = THRESHOLD if threshold is None else threshold
    ids = [k for k, v in portraits.items() if v and Path(v).is_file()]
    vec = {k: embed(portraits[k]) for k in ids}
    out = []
    for n, a in enumerate(ids):
        for b in ids[n + 1:]:
            s = float(vec[a] @ vec[b])
            if s >= t:
                out.append((a, b, round(s, 3)))
    return sorted(out, key=lambda r: -r[2])
