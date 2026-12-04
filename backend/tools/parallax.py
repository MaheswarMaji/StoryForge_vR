#!/usr/bin/env python
"""2.5D "living still" for StoryForge: a parallax camera move over one approved frame plus light/atmosphere effects. CPU only.

Depth: Depth-Anything-V2 small (vits) from ~/studio/runtime/vision, cached next to the output as <frame>.depth.npy.
Camera: backward warp where magnification and lateral drift grow with nearness, so the foreground moves against the
background (technique of ~/studio/tools/studio_shot_2p5d_v001). Geometry is never regenerated, so identity cannot drift.
FX (mood presets): bloom, breathing light shafts, drifting mist, haze, film grain. No particle layers: the studio director
rejected uniform particles (fx_v002 "pink snow" rule), so none are drawn here.

Env: ~/studio/runtime/envs/vision (torch + cv2). Usage:
  parallax.py --image F.png --out O.mp4 --seconds 7.5 --w 1080 --h 1920 --camera zoom_in --fx devotional --seed 3
"""
import argparse
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

DA = Path.home() / "studio/runtime/vision/Depth-Anything-V2"
FX = {  # bloom, rays, mist, haze, grain (strengths); rays need a bright region to emit. Grain only for dark moods (it
        # defeats compression, so it stays light)
    "devotional": (0.35, 0.22, 0.0, 0.10, 0.0),
    "moral": (0.25, 0.12, 0.0, 0.08, 0.0),
    "happy": (0.30, 0.10, 0.0, 0.05, 0.0),
    "suspense": (0.10, 0.0, 0.30, 0.18, 0.010),
    "horror": (0.05, 0.0, 0.40, 0.25, 0.016),
    "sad": (0.10, 0.0, 0.18, 0.20, 0.0),
    "action": (0.15, 0.0, 0.0, 0.05, 0.0),
    "none": (0.0, 0.0, 0.0, 0.0, 0.0),
}


def cache_fresh(cache: Path, image: Path) -> bool:
    """The depth map belongs to the picture it was computed from (2026-11-22: a replaced still was warped with the old
    picture's map — the removed queen came back as a dark silhouette)."""
    return cache.exists() and cache.stat().st_mtime >= Path(image).stat().st_mtime


def depth_map(img: np.ndarray, cache: Path, image: Path) -> np.ndarray:
    if cache_fresh(cache, image):
        d = np.load(cache).astype(np.float32)
        if d.shape == img.shape[:2]:
            return d
    import torch
    torch.set_num_threads(4)
    sys.path.insert(0, str(DA))
    from depth_anything_v2.dpt import DepthAnythingV2
    m = DepthAnythingV2(encoder="vits", features=64, out_channels=[48, 96, 192, 384])
    m.load_state_dict(torch.load(DA / "checkpoints/depth_anything_v2_vits.pth", map_location="cpu"))
    m = m.eval()
    with torch.no_grad():
        d = m.infer_image(img, 518).astype(np.float32)        # disparity: larger = nearer
    d = (d - d.min()) / max(1e-6, float(d.max() - d.min()))
    np.save(cache, d.astype(np.float16))
    return d


def prep_depth(d: np.ndarray, k: int) -> np.ndarray:
    """Dilate the foreground then blur: thin near structures move with their neighbourhood instead of tearing."""
    d = cv2.dilate(d, np.ones((k, k), np.uint8))
    return cv2.GaussianBlur(d, (0, 0), k / 4)


def ease(t):
    return t * t * (3 - 2 * t)


def warp_maps(disp, t, camera, strength=1.0):
    h, w = disp.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    e = ease(t)
    cx, cy = w / 2, h * 0.45
    zoom = {"zoom_in": 0.06, "zoom_out": -0.06, "static": 0.015}.get(camera, 0.03) * strength
    pan = {"pan_left": -1.0, "pan_right": 1.0}.get(camera, 0.0) * 0.035 * w * strength
    tilt = {"tilt_up": 1.0, "tilt_down": -1.0}.get(camera, 0.0) * 0.035 * h * strength
    if zoom < 0:  # pull back: start pushed in, end wide
        e, zoom = 1 - e, -zoom
    d = disp
    for _ in range(2):  # refine with the depth at the (approximate) source position
        s = 1.05 + zoom * e * (0.5 + d)   # 5% base magnification keeps pans/drift off the frame edge
        mx = cx + (xx - cx) / s - (pan * e) * (0.35 + d) + pan * 0.5
        my = cy + (yy - cy) / s - (tilt * e) * (0.35 + d) + tilt * 0.5
        d = cv2.remap(disp, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    return mx, my


def fbm(h, w, seed, base=4, octaves=5):
    r = np.random.default_rng(seed)
    acc = np.zeros((h, w), np.float32)
    amp = tot = 0.0
    amp = 1.0
    for o in range(octaves):
        g = base * 2 ** o
        n = r.random((g, max(2, g * w // max(1, h)))).astype(np.float32)
        acc += amp * cv2.resize(n, (w, h), interpolation=cv2.INTER_CUBIC)
        tot += amp
        amp *= 0.5
    acc /= tot
    return (acc - acc.min()) / (acc.max() - acc.min() + 1e-6)


def screen(img, add):
    return 255.0 - (255.0 - img) * (1.0 - np.clip(add, 0, 255) / 255.0)


def render(img, disp, seconds, fps, camera, fx, seed, out):
    h, w = disp.shape
    k = min(h, w) / 1080.0
    bloom_s, rays_s, mist_s, haze_s, grain_s = FX.get(fx, FX["none"])
    P = img.astype(np.float32)
    # static layers (computed once, animated by intensity/offset)
    if haze_s:
        P = P * (1 - (haze_s * (1 - disp) ** 2)[..., None]) + np.array([200, 205, 210], np.float32) * (haze_s * (1 - disp) ** 2)[..., None]
    bloom = None
    if bloom_s:
        hi = np.clip(P - 190.0, 0, None)
        bloom = cv2.GaussianBlur(hi, (0, 0), 22 * k) * bloom_s * 4.0
    rays = None
    if rays_s:
        lum = cv2.cvtColor(np.clip(P, 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
        src = np.clip((lum - 0.72) / 0.28, 0, 1) * (disp < 0.45)
        if src.mean() > 0.002:
            ys, xs = np.nonzero(src > 0.5)
            sun = (float(xs.mean()), float(ys.min())) if len(xs) else (w / 2, 0.0)
            acc = np.zeros_like(src)
            wgt = 1.0
            for i in range(28):
                s = 1.0 + 0.02 * (i + 1)
                M = np.float32([[s, 0, (1 - s) * sun[0]], [0, s, (1 - s) * sun[1]]])
                acc += wgt * cv2.warpAffine(src, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
                wgt *= 0.93
            rays = acc / (acc.max() + 1e-6)
    mist = None
    if mist_s:
        mist = fbm(h, w * 2, seed, base=4) * 0.6 + fbm(h, w * 2, seed + 1, base=8) * 0.4
        far = (1 - disp) ** 1.3
    Dw = prep_depth(disp, max(3, int(round(21 * k)) | 1))
    rng = np.random.default_rng(seed + 11)

    n = max(2, int(round(seconds * fps)))
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}",
                          "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                          "-pix_fmt", "yuv420p", str(out)], stdin=subprocess.PIPE)
    for i in range(n):
        t = i / (n - 1)
        tt = i / fps
        F = P.copy()
        if bloom is not None:
            F = screen(F, bloom * (0.85 + 0.15 * np.sin(2 * np.pi * tt / 5.0)))
        if rays is not None:
            r = rays * rays_s * (0.75 + 0.25 * np.sin(2 * np.pi * tt / 4.0))
            F = 255 - (255 - F) * (1 - r[..., None] * np.array([0.80, 0.92, 1.0], np.float32))
        if mist is not None:
            off = int(tt * 14 * k) % w
            m = np.roll(mist, -off, axis=1)[:, :w]
            a = np.clip(mist_s * far * (0.45 + 0.9 * (m - 0.5)), 0, 0.55)[..., None]
            F = F * (1 - a) + np.array([215, 212, 208], np.float32) * a
        mx, my = warp_maps(Dw, t, camera)
        F = cv2.remap(F, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
        if grain_s:
            F = F + rng.normal(0, grain_s * 255, (h, w, 1)).astype(np.float32)
        p.stdin.write(np.clip(F, 0, 255).astype(np.uint8).tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg encode failed")


def fit(img, w, h):
    """Cover-crop to the canvas (the caller already blurred-filled very different shapes)."""
    ih, iw = img.shape[:2]
    s = max(w / iw, h / ih)
    img = cv2.resize(img, (round(iw * s), round(ih * s)), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    y, x = (img.shape[0] - h) // 2, (img.shape[1] - w) // 2
    return img[y:y + h, x:x + w]


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--image", required=True)
    a.add_argument("--out", required=True)
    a.add_argument("--seconds", type=float, default=6.0)
    a.add_argument("--fps", type=int, default=30)
    a.add_argument("--w", type=int, default=1080)
    a.add_argument("--h", type=int, default=1920)
    a.add_argument("--camera", default="zoom_in")
    a.add_argument("--fx", default="none")
    a.add_argument("--seed", type=int, default=0)
    args = a.parse_args()
    cv2.setNumThreads(4)
    src = cv2.imread(args.image)
    if src is None:
        raise SystemExit(f"cannot read {args.image}")
    img = fit(src, args.w, args.h)
    cache = Path(f"{args.image}.depth{args.w}x{args.h}.npy")
    disp = depth_map(img, cache, args.image)
    if disp.shape != img.shape[:2]:
        disp = cv2.resize(disp, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR)
    render(img, disp, args.seconds, args.fps, args.camera, args.fx, args.seed, args.out)


if __name__ == "__main__":
    main()
