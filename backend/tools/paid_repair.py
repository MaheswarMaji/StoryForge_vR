"""Still repair on the PAID Gemini key (owner 2026-11-22: monthly budget ₹1000; audits run on the free keys,
tools/free_audit.py; images on the cheapest model that keeps quality).

  paid_repair.py batch <edits.json>     submit edits, wait, save candidate stills (never applied here)
  paid_repair.py collect <batches/id>   fetch a batch that outlasted the wait
  paid_repair.py spend                  this month's ledger total

edits.json = [{"story": id, "scene": 1-based, "instruction": "...", "base": optional path, "refs": [optional paths],
               "size": optional [width, height]}]

Only gemini-3.1-flash-lite-image through the Batch API: $0.0168 an image, half the standard price, same model.
Pipeline repairs and manual edits share the same budget ledger.
Every image reserves its worst-case cost first and is refused past CAP_INR; an unknown outcome keeps its reservation."""
import argparse
import asyncio
import base64
import fcntl
import json
import tempfile
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv

load_dotenv(ROOT / ".env")
import httpx

WORK = ROOT.parent / "storage" / "gemini_paid"
LEDGER = WORK / "ledger.json"
API = "https://generativelanguage.googleapis.com/v1beta"
CAP_INR = 475.0              # owner 2026-11-22: "place the cap to 450" (monthly budget 1000); raised to 475 by owner 2026-11-27 (paid key recharged, sticktoons voices)
INR_PER_USD = 95.0 * 1.18    # deliberately high rate + GST
MODEL = "gemini-3.1-flash-lite-image"
# Batch tier, USD per 1M tokens, ai.google.dev/gemini-api/docs/pricing read 2026-11-22
PRICE = {"in": 0.125, "out": 0.75, "image": 15.0}
WAIT_S = 3600
REPAIR_CAP_INR = 20.0
VIDEO_CAP_INR = 50.0
IMAGE_LIMITS = {"portrait": 8, "scene": 10, "repair": 6}
CONTEXT_BYTES = 64000


class OverBudget(RuntimeError):
    pass


def inr(tokens_in, tokens_out, image_tokens=0):
    return (tokens_in * PRICE["in"] + tokens_out * PRICE["out"] + image_tokens * PRICE["image"]) / 1e6 * INR_PER_USD


def _ledger(change):
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.with_suffix(".lock").open("a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        rows = json.loads(LEDGER.read_text()) if LEDGER.exists() else []
        result = change(rows)
        with tempfile.NamedTemporaryFile(mode="w", dir=LEDGER.parent, delete=False) as tmp:
            json.dump(rows, tmp, indent=1)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, LEDGER)
        return result


def month():
    return datetime.now(timezone.utc).strftime("%Y-%m")


def spent(rows=None):
    if rows is None:
        return _ledger(spent)
    return sum(r["inr"] for r in rows if r["month"] == month())


def reservation_cost():
    return inr(16000, 0, 2048)


def allowance(rows, story, purpose, scope, worst):
    video = [r for r in rows if r.get("story") == story]
    used = sum(1 for r in video if r.get("purpose", "repair") == purpose and r["inr"] > 0)
    remaining = min(CAP_INR - spent(rows), VIDEO_CAP_INR - sum(r["inr"] for r in video))
    if purpose == "repair":
        repair = sum(r["inr"] for r in video if r.get("purpose", "repair") == purpose
                     and (r.get("repair_id") or story) == scope)
        remaining = min(remaining, REPAIR_CAP_INR - repair)
    return max(0, min(IMAGE_LIMITS[purpose] - used, int(remaining / worst)))


def available_images(scope, purpose="repair", story=None):
    story = story or scope.split("/")[0]
    worst = worst_cost(purpose)
    return _ledger(lambda rows: allowance(rows, story, purpose, scope, worst))


def worst_cost(purpose):
    if purpose == "repair":
        return reservation_cost()
    return inr(CONTEXT_BYTES + 16000, 0, 2048)


def reserve(what, worst, count, edits):
    """All images of a batch or none. Legacy ledger entries are repair images."""
    if not edits or len(edits) != count:
        raise ValueError("invalid batch size")
    story = edits[0]["story"]
    purpose = edits[0].get("purpose", "repair")
    scope = edits[0].get("repair_id") or story
    if purpose not in IMAGE_LIMITS or any(
        (e["story"], e.get("purpose", "repair"), e.get("repair_id") or e["story"]) != (story, purpose, scope)
        for e in edits
    ):
        raise ValueError("submit one story, purpose and repair cycle per batch")
    def add(rows):
        existing = {r.get("request_id") for r in rows}
        requests = [e.get("request_id") for e in edits if e.get("request_id")]
        if existing.intersection(requests) or len(requests) != len(set(requests)):
            raise OverBudget("repair request already submitted or reserved")
        if count > allowance(rows, story, purpose, scope, worst):
            raise OverBudget("monthly, video or image allowance exhausted")
        ids = [uuid.uuid4().hex for _ in range(count)]
        rows.extend({"id": i, "month": month(), "model": MODEL + " batch", "what": what, "inr": worst,
                     "purpose": purpose, "state": "reserved", "story": e["story"], "repair_id": e.get("repair_id") or e["story"],
                     "request_id": e.get("request_id")} for i, e in zip(ids, edits))
        return ids
    return _ledger(add)


def settle(rid, amount, state):
    def put(rows):
        next(r for r in rows if r.get("id") == rid).update(inr=amount, state=state)
    _ledger(put)


def _headers():
    return {"x-goog-api-key": os.environ["GEMINI_API_KEY_Paid"].strip()}


def _part(path, edge):
    from services.gemini_repair import jpeg
    return {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(jpeg(Path(path), edge)).decode()}}


def request(e):
    from PIL import Image
    frame = ROOT / "media" / "frames" / e["story"] / f"{e['scene'] - 1:02d}.png"
    refs = e.get("refs") or []
    instruction = e["instruction"]
    production = e.get("purpose") in ("portrait", "scene")
    limit = CONTEXT_BYTES if production else 4000
    if len(refs) > 3 or len(instruction.encode()) > limit:
        raise ValueError("Image instruction exceeds reserved input budget")
    parts = [_part(r, 768) for r in refs]
    if production:
        size = tuple(e["size"])
    else:
        base = e.get("base") or frame
        with Image.open(base) as im:
            size = tuple(e.get("size") or im.size)
        parts.insert(0, _part(base, 1280))
        instruction = "Edit the FIRST image. " + instruction + " Keep unrelated details unchanged."
    parts.append({"text": instruction + " Reference portraits establish identity. No text, logo or watermark."})
    body = {"contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseModalities": ["IMAGE"], "maxOutputTokens": 2048,
                                 "imageConfig": {"aspectRatio": "1:1" if size[0] == size[1] else ("16:9" if size[0] > size[1] else "9:16")}}}
    return body, size


def existing_batch(request_id):
    for manifest in (WORK / "batches").glob("*.json"):
        batch = json.loads(manifest.read_text())
        if any(item.get("request_id") == request_id for item in batch["items"]):
            return batch["name"]
    return None


async def submit(client, edits):
    built = [request(e) for e in edits]
    ids = reserve("batch image", worst_cost(edits[0].get("purpose", "repair")), len(edits), edits)
    requests = [{"request": body, "metadata": {"key": str(i)}} for i, (body, _) in enumerate(built)]
    r = await client.post(f"{API}/models/{MODEL}:batchGenerateContent", headers=_headers(), json={
        "batch": {"display_name": "storyforge still repair", "input_config": {"requests": {"requests": requests}}}})
    if r.status_code != 200:
        if r.status_code in {400, 401, 403, 404, 413, 429}:
            for i in ids:
                settle(i, 0.0, f"refused {r.status_code}")
        raise RuntimeError(f"batch {r.status_code}: {r.text[:400]}".replace(_headers()["x-goog-api-key"], "<key>"))
    name = r.json()["name"]
    d = WORK / "batches"
    d.mkdir(parents=True, exist_ok=True)
    manifest = d / f"{name.split('/')[-1]}.json"
    manifest.with_suffix(".tmp").write_text(json.dumps(
        {"name": name, "items": [{**e, "size": size, "rid": i} for e, (_, size), i in zip(edits, built, ids)]}, indent=1))
    manifest.with_suffix(".tmp").replace(manifest)
    print(f"submitted {name}: {len(edits)} image(s)", flush=True)
    return name


async def collect(client, name, wait=WAIT_S, every=20, *, request_ids=None):
    from PIL import Image, ImageOps
    items = json.loads((WORK / "batches" / f"{name.split('/')[-1]}.json").read_text())["items"]
    until = time.monotonic() + wait
    while True:
        r = await client.get(f"{API}/{name}", headers=_headers())
        r.raise_for_status()
        op = r.json()
        if op.get("done"):
            break
        if time.monotonic() > until:
            print(f"still running: collect later with  paid_repair.py collect {name}", flush=True)
            return []
        await asyncio.sleep(every)
    out = (op.get("response") or {}).get("inlinedResponses") or {}
    rows = out.get("inlinedResponses") or []
    saved = []
    for pos, row in enumerate(rows):
        it = items[int((row.get("metadata") or {}).get("key", pos))]
        if request_ids is not None and it.get("request_id") not in request_ids:
            continue
        resp = row.get("response")
        if not resp:
            settle(it["rid"], 0.0, "failed")
            print(f"FAILED {it['story']} scene {it['scene']}: {str(row.get('error'))[:200]}")
            continue
        u = resp.get("usageMetadata")
        if u:
            img = sum(d.get("tokenCount", 0) for d in u.get("candidatesTokensDetails") or [] if d.get("modality") == "IMAGE")
            img = img or u.get("candidatesTokenCount", 0)
            text = max(0, u.get("candidatesTokenCount", 0) - img) + u.get("thoughtsTokenCount", 0)
            settle(it["rid"], inr(u.get("promptTokenCount", 0), text, img), "done")
        cand = (resp.get("candidates") or [{}])[0]
        data = next((p["inlineData"]["data"] for p in (cand.get("content") or {}).get("parts") or []
                     if p.get("inlineData") and not p.get("thought")), None)
        if not data:
            print(f"NO IMAGE {it['story']} scene {it['scene']}: {cand.get('finishReason')}")
            continue
        folder = WORK / it["story"] / "candidates"
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"{it['scene'] - 1:02d}"
        version = it["rid"] if request_ids is not None else len(list(folder.glob(stem + ".*.png"))) + 1
        path = folder / f"{stem}.{version}.png"
        if not path.exists():
            with Image.open(BytesIO(base64.b64decode(data))) as im:
                tmp = path.with_suffix(".tmp")
                ImageOps.fit(im.convert("RGB"), tuple(it["size"]), Image.LANCZOS).save(tmp, format="PNG")
                tmp.replace(path)
        saved.append(path)
        print(f"candidate {path}", flush=True)
    if not rows:
        print(f"batch ended without images: {str(op.get('error') or op.get('metadata', {}).get('state'))[:300]}")
    return saved


async def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("batch").add_argument("spec")
    sub.add_parser("collect").add_argument("name")
    sub.add_parser("spend")
    a = ap.parse_args()
    async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=30)) as client:
        if a.cmd == "batch":
            await collect(client, await submit(client, json.loads(Path(a.spec).read_text())))
        elif a.cmd == "collect":
            await collect(client, a.name)
    print(f"month total ₹{spent():.2f} of ₹{CAP_INR:.0f}")


if __name__ == "__main__":
    asyncio.run(main())
