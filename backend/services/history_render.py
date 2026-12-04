"""Ages of India scenes in the render pipeline (pipeline._render_segment / _ai_frame / produce_video):

frame(ctx, i, chunk, out)   map scenes → services/history_maps (accurate, CPU); photo scenes → a licensed Wikimedia
                            Commons photograph (services/commons_photos), cover-cropped to the canvas, its credit kept
                            in media.photo_credits.<i>. False when no photo is found: the scene is painted instead
                            (chunk.history_fallback, so it gets the character check like any painting).
painting_prompt(ctx, chunk) the image prompt for history paintings (no mythology wording; the period design guide)
overlays(ctx)               cards over the finished scene videos before assembly: title card on the first 'promise'
                            scene, name cards, place/date stamps, photo credits. The scene's own video is kept as
                            NN.base.mp4, so a re-run never stacks cards twice; a re-rendered scene gets its cards anew."""
import asyncio
import hashlib
import json
from pathlib import Path

from PIL import Image

from db import db
from services.ocr import MEDIA_ROOT


async def frame(ctx: dict, i: int, chunk: dict, out: Path) -> bool:
    from services import media
    W, H = media.canvas()
    kind = chunk.get("scene_kind")
    try:
        if kind == "map":
            from services import history_maps as hm
            spec = chunk.get("map") or {}
            # a "… River" place is named along its course, not centred on (it may have no gazetteer point)
            pts = [hm.coords(p) for p in spec.get("places") or []
                   if not hm.is_river(p.get("name")) or p.get("name") in hm.GAZETTEER]
            center = ([sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)] if pts else [78.0, 21.0])
            img = await asyncio.to_thread(hm.render, {"center": center, "span_km": float(spec.get("span_km") or 500)},
                                          spec.get("places") or [], spec.get("routes") or [], spec.get("title") or "",
                                          None, W, H)
            img.save(out)
            return True
        if kind == "photo":
            from services import commons_photos as cp
            used = {v.get("title") for v in ((ctx["story"].get("media") or {}).get("photo_credits") or {}).values()}
            used |= ctx.setdefault("photos_used", set())
            cands = [c for c in await asyncio.to_thread(cp.search, chunk.get("photo") or "") if c["title"] not in used]
            if not cands:
                raise LookupError(f"no licensed photo for {chunk.get('photo')!r}")
            c = cands[0]
            src = await asyncio.to_thread(cp.fetch, c, MEDIA_ROOT / "photos" / ctx["story_id"])
            with Image.open(src) as im:
                im = im.convert("RGB")
                k = max(W / im.width, H / im.height)
                im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
                x, y = (im.width - W) // 2, (im.height - H) // 2
                im.crop((x, y, x + W, y + H)).save(out)
            ctx["photos_used"].add(c["title"])
            await db.stories.update_one({"_id": ctx["story_id"]}, {"$set": {f"media.photo_credits.{i}": {
                "title": c["title"], "credit_line": cp.credit_line(c), "page": c["page"], "licence": c["licence"],
                "author": c["author"]}}})
            return True
    except Exception as e:
        print(f"[history] scene {i + 1} ({kind}): {str(e)[:160]} — painted instead", flush=True)
    chunk["history_fallback"] = True
    return False


def painting_prompt(ctx: dict, chunk: dict) -> str:
    from services import scene_direction
    story = ctx["story"]
    bible = (story.get("period_bible") or {}).get("text") or ""
    return (f"ART DIRECTION: {ctx['style']}. "
            f"CHARACTERS (keep every face, costume and age exactly as the attached reference): {ctx['anchor']} "
            f"SCENE: {chunk.get('visual') or ''} {scene_direction.direction(story, chunk)} "
            + (f"PERIOD DESIGN (follow exactly): {bible} " if bible else "")
            + "Wide 16:9 cinematic composition, historically accurate clothing, armour, weapons and architecture of the "
              "period and region, natural anatomy and hands, expressive faces, layered depth, one warm light source, "
              "highly detailed. No text, no lettering, no watermark, no modern objects, no blood or gore.")


def _layers(story: dict, i: int, chunk: dict, first_promise: int, w: int, h: int):
    """[(PIL RGBA, start, end)] for scene i."""
    from services import history_cards as hc
    out = []
    if i == first_promise and story.get("title_english"):
        out.append((hc.title_card(story["title_english"], "Ages of India", w=w, h=h), 0.2, 3.4))
    if chunk.get("name_card"):
        nc = chunk["name_card"]
        out.append((hc.name_card(nc.get("name", ""), nc.get("role", ""), nc.get("dates", ""), w=w, h=h), 0.4, 4.4))
    if chunk.get("stamp"):
        st = chunk["stamp"]
        out.append((hc.stamp(st.get("place", ""), st.get("year", ""), w=w, h=h), 0.3, 3.8))
    credit = (((story.get("media") or {}).get("photo_credits") or {}).get(str(i)) or {}).get("credit_line")
    if credit:
        out.append((hc.credit(credit, w=w, h=h), 0.0, 99.0))
    return out


async def overlays(ctx: dict):
    from services import media
    sid = ctx["story_id"]
    story = await db.stories.find_one({"_id": sid}) or ctx["story"]
    chunks = (story.get("script") or {}).get("chunks") or []
    first_promise = next((k for k, c in enumerate(chunks) if c.get("section") == "promise"), -1)
    for i, chunk in enumerate(chunks):
        clip = MEDIA_ROOT / "clips" / sid / f"{i:02d}.mp4"
        if chunk.get("excluded") or not clip.exists():
            continue
        w, h = media._media_size(clip)
        layers = _layers(story, i, chunk, first_promise, w, h)
        base = clip.with_name(f"{i:02d}.base.mp4")
        marker = clip.with_name(f"{i:02d}.overlay.json")
        sig = hashlib.sha1(json.dumps([str(chunk.get(k)) for k in ("name_card", "stamp")]
                                      + [first_promise == i, story.get("title_english"),
                                         str(((story.get("media") or {}).get("photo_credits") or {}).get(str(i)))]
                                      ).encode()).hexdigest()[:12]
        if marker.exists():
            m = json.loads(marker.read_text())
            if clip.stat().st_mtime > marker.stat().st_mtime + 1:   # the scene was re-rendered: its video is the base
                base.unlink(missing_ok=True)
            elif m.get("sig") == sig:
                continue
        if not layers:
            continue
        if not base.exists():
            clip.replace(base)
        dur = media.ffprobe_duration(base)
        args, fc, last = ["ffmpeg", "-y", "-i", str(base)], [], "[0:v]"
        tmpdir = MEDIA_ROOT / "tmp"
        tmpdir.mkdir(parents=True, exist_ok=True)
        for n, (img, a, b) in enumerate(layers, start=1):
            png = tmpdir / f"{sid}-ov-{i:02d}-{n}.png"
            img.save(png)
            b = min(b, dur - 0.1)
            args += ["-loop", "1", "-t", f"{dur:.2f}", "-i", str(png)]
            fade = (f"fade=t=in:st={a:.2f}:d=0.4:alpha=1,fade=t=out:st={max(a, b - 0.4):.2f}:d=0.4:alpha=1"
                    if b < dur - 0.2 else f"fade=t=in:st={a:.2f}:d=0.4:alpha=1")
            fc.append(f"[{n}:v]format=rgba,{fade}[o{n}]")
            fc.append(f"{last}[o{n}]overlay=0:0:shortest=1[v{n}]")
            last = f"[v{n}]"
        await media.run_ffmpeg(*args, "-filter_complex", ";".join(fc), "-map", last, "-map", "0:a?", "-c:v", "libx264",
                               "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy",
                               "-t", f"{dur:.3f}", str(clip) + ".ov.mp4")
        Path(str(clip) + ".ov.mp4").replace(clip)
        marker.write_text(json.dumps({"sig": sig, "layers": len(layers)}))
        for n in range(1, len(layers) + 1):
            (tmpdir / f"{sid}-ov-{i:02d}-{n}.png").unlink(missing_ok=True)
