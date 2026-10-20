"""Transparent cut-out for library elements (run in env studio/runtime/envs/asr-v001, CPU).
Usage: cutout.py SRC.png DST.png  — prints JSON {"coverage", "ok"} (ok = subject is a sane share of the frame)."""
import json, os, sys
os.environ.setdefault("U2NET_HOME", os.path.expanduser("~/studio/models/rembg"))
from PIL import Image
from rembg import new_session, remove

src, dst = sys.argv[1], sys.argv[2]
session = new_session(os.environ.get("CUTOUT_MODEL", "isnet-general-use"))
img = Image.open(src).convert("RGB")
out = remove(img, session=session, post_process_mask=True)
alpha = out.getchannel("A")
bbox = alpha.point(lambda v: 255 if v > 128 else 0).getbbox()
coverage = sum(1 for v in alpha.getdata() if v > 128) / (img.width * img.height)
if bbox:
    pad = 8
    out = out.crop((max(0, bbox[0] - pad), max(0, bbox[1] - pad), min(img.width, bbox[2] + pad), min(img.height, bbox[3] + pad)))
out.save(dst)
print(json.dumps({"coverage": round(coverage, 3), "ok": 0.03 < coverage < 0.9, "size": out.size}))
