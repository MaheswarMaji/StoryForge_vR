import asyncio
import hashlib
import json
import math
import os
import re
import shutil
import time
from pathlib import Path

from db import db
from models import utcnow
from services import agents, captions, media, render_opts, scene_direction, shots
from services.catalog import CLIP_ENGINES
from services.ocr import MEDIA_ROOT
from services.limits import MAX_SCENES, render_chunks, story_limits


def _add_cost(cost: dict, kind: str, amount: float):
    cost[kind] = round(cost.get(kind, 0.0) + amount, 5)
    cost["total"] = round(cost.get("llm", 0.0) + cost.get("tts", 0.0) + cost.get("image", 0.0), 5)


async def _save_cost(story_id: str, kind: str, amount: float):
    await db.stories.update_one(
        {"_id": story_id},
        {"$inc": {f"cost.{kind}": round(amount, 5), "cost.total": round(amount, 5)},
         "$set": {"updated_at": utcnow()}},
    )


async def set_story_async(story_id, **kw):
    kw["updated_at"] = utcnow()
    await db.stories.update_one({"_id": story_id}, {"$set": kw})


async def _load_story(story_id):
    story = await db.stories.find_one({"_id": story_id})
    if not story:
        raise RuntimeError("story not found")
    return story


async def _load_channel(story):
    channel = await db.channels.find_one({"_id": story["channel_id"]})
    if not channel:
        from bson import ObjectId
        try:
            channel = await db.channels.find_one({"_id": ObjectId(story["channel_id"])})
        except Exception:
            channel = None
    if not channel:
        raise RuntimeError(f"channel {story['channel_id']} not found")
    return channel


# ================= AI-story pipeline =================

async def _source_text(story):
    book = await db.books.find_one({"_id": story["book_id"]}) if story.get("book_id") else None
    if story.get("policy", {}).get("summary"):
        return story["policy"]["summary"]
    if book and story.get("source_text"):
        return story["source_text"]  # the story's own pages (tasks.run_segment_job), not the book's opening pages
    if book and book.get("pages"):
        a, b = int(story.get("page_start") or 0), int(story.get("page_end") or 0)
        own = [p["text"] for p in book["pages"] if p.get("text") and a and a <= p.get("page", 0) <= max(a, b) + 1]
        return "\n".join(own or [p["text"] for p in book["pages"] if p.get("text")])
    return story.get("conflict", "") + " " + story.get("climax", "") + " " + story.get("moral", "")


async def _native_narration(story_id, story, channel, chunks, setp=None):
    """Narration must be in the language's own script before TTS (romanised Hindi is read with English phonetics).
    Rewrites only the offending lines and re-voices only those scenes."""
    code = agents.script_language(story, channel)
    try:
        fixed, cost = await agents.native_script_voiceovers(chunks, code)
    except Exception as e:
        print(f"[pipeline] native-script narration check unavailable: {str(e)[:160]}", flush=True)
        return chunks
    if not fixed:
        return chunks
    if setp:
        await setp(3, f"Narration rewritten in native script ({len(fixed)} scene(s))")
    for i, t in fixed.items():
        chunks[i]["voiceover"] = t
        # new narration only: keep the approved still (and the cached studio take); re-voice and re-compose
        (MEDIA_ROOT / "audio" / story_id / f"{i:02d}.mp3").unlink(missing_ok=True)
        (MEDIA_ROOT / "clips" / story_id / f"{i:02d}.mp4").unlink(missing_ok=True)
    story["script"]["chunks"] = chunks
    await _save_cost(story_id, "llm", cost)
    await db.stories.update_one({"_id": story_id}, {"$set": {"script.chunks": chunks}})
    print(f"[pipeline] narration rewritten in native script for scenes {sorted(i + 1 for i in fixed)}", flush=True)
    return chunks


async def _editor_pass(story_id, story, channel, set_story):
    """Editor & fact-check agent: verify the script against the source, apply corrections."""
    editor = {}
    try:
        editor, edit_cost = await agents.editor_pass(story, channel, await _source_text(story))
        from services.pipeline_guard import normalize_editor_output
        editor = normalize_editor_output(editor, story["script"]["chunks"])
        await _save_cost(story_id, "llm", edit_cost)
        chunks = story["script"]["chunks"]
        applied = 0
        changed = set()
        import difflib
        before_dups = len(_dup_lines(chunks))
        backup = [dict(c) for c in chunks]
        for c in (editor.get("corrections") or []):
            if not isinstance(c, dict):
                continue
            idx = int(c.get("index", -1))
            vo = str(c.get("voiceover") or "")
            if vo and 0 <= idx < len(chunks) and any(
                    j != idx and difflib.SequenceMatcher(None, vo, str(o.get("voiceover") or "")).ratio() > 0.8
                    for j, o in enumerate(chunks)):
                print(f"[pipeline] editor correction for scene {idx + 1} rejected: it copies another scene's line", flush=True)
                continue
            if 0 <= idx < len(chunks):
                touched = False
                for k in ("voiceover", "visual", "video_prompt"):
                    # diff-check: only invalidate a segment when its text truly changes,
                    # so re-running produce reuses every already-rendered asset.
                    if c.get(k) and chunks[idx].get(k) != c[k]:
                        chunks[idx][k] = c[k]
                        changed.add(idx)
                        touched = True
                if touched:
                    applied += 1
        hook_line = editor.get("hook_line") or ""
        if hook_line and chunks and chunks[0].get("voiceover") != hook_line:
            chunks[0]["voiceover"] = hook_line
            changed.add(0)
        if len(_dup_lines(chunks)) > before_dups:  # the pass made the script repeat itself: keep the script as it was
            print(f"[pipeline] editor pass reverted for {story_id}: it introduced repeated narration", flush=True)
            chunks[:] = backup
            changed, applied = set(), 0
        if changed:
            _invalidate_caches(story_id, changed)  # only the edited segments re-render
            story["script"]["chunks"] = chunks
        # 2026-11-12: "factual_ok": false with NO fact error listed came from style/repetition polish and rejected
        # Usha & Aniruddha (notes: visual repetition, hook, a drafting error) — only a named fact error counts
        fact_errors = [f for f in (editor.get("fact_errors") or []) if isinstance(f, dict) and str(f.get("wrong") or "").strip()]
        factual_ok = editor.get("factual_ok")
        if factual_ok is False and isinstance(editor.get("fact_errors"), list) and not fact_errors:
            factual_ok = True
            editor["factual_ok"] = True  # callers decide on a second pass from this, too
            print(f"[pipeline] editor for {story_id}: 'not factual' without any fact error listed — treated as factual", flush=True)
        story["script"]["editor"] = {
            "factual_ok": factual_ok,
            "fact_errors": fact_errors[:10],
            "silence_before_index": editor.get("silence_before_index", -1),
            "corrections_applied": applied + (1 if hook_line else 0),
            "notes": editor.get("editor_notes", []),
        }
        # the editor's own estimate graded its own edits (95 for a broken script): kept as a note only; the score that
        # counts comes from services/virality (story gate below)
        story["script"]["editor_viral_estimate"] = editor.get("viral_score", {})
        await set_story(script=story["script"])
        return story["script"]["chunks"], editor
    except Exception as e:
        print(f"[pipeline] editor pass unavailable ({str(e)[:140]}) — "
              f"proceeding with the raw script", flush=True)
        story["script"]["editor"] = {"unavailable": True, "reason": str(e)[:200]}
        try:
            await set_story(script=story["script"])
        except Exception:
            pass
        return story["script"].get("chunks") or [], editor


async def _character_sheet(story_id, story, mode, anchor, style):
    from services import router

    char_path = MEDIA_ROOT / "char" / f"{story_id}.png"
    if not char_path.exists():
        result = await router.image(
            f"STRICT VISUAL CONTINUITY REFERENCE. {anchor} "
            f"Render a clean full-body character lineup and small environment swatches in exactly this art direction: {style}. "
            "Show every named recurring character once, clearly separated, with stable face, hair, clothing colors, accessories, build and aura. "
            "Indian miniature-painting linework and materials where requested. Neutral backdrop, delicate ornamental border, no labels, no text, no watermark.",
            char_path, session=f"char-{story_id}", quality_required=True)
        if result.get("provider") not in ("procedural", "pexels"):
            await _save_cost(story_id, "image", media.IMAGE_PRICE)
    return char_path


async def _storyboard_poster(story_id, chunks, style, anchor, char_path, channel, set_story, setp, job_id):
    from job_queue import is_cancelled, JobCancelled
    from services import storyboard

    if job_id and is_cancelled(job_id):
        raise JobCancelled()
    await set_story_async(story_id, stage="Storyboard poster")
    await setp(8, "One-shot storyboard: all slides in a single image")
    slides = await storyboard.generate_storyboard(
        chunks, MEDIA_ROOT / "frames" / story_id, style, anchor, char_path, channel)
    await setp(30, f"Poster sliced into {len(slides)} slides")
    return slides


async def _narrator(story: dict) -> str:
    """'edge' or 'local' — ONE narrator engine for the whole video, decided once (owner 2026-11-07: permanent solution
    to the voice issue). Edge sat behind the network's proxy for weeks; scene-by-scene fallbacks failed renders (Kokoro
    stalls) or mixed two voices in one video (the final gate blocks that). A recorded choice is kept (scene redos stay
    on it); a story that already has Edge narration stays Edge; otherwise Edge only if it answers now, else Kokoro."""
    from services import router
    m = story.get("media") or {}
    if m.get("narrator") in ("edge", "local"):
        return m["narrator"]
    aud = MEDIA_ROOT / "audio" / story["_id"]
    if any(aud.glob("*.mp3.words.json")):
        choice = "edge"
    else:
        choice = "edge" if await asyncio.to_thread(router.edge_reachable) else "local"
    await db.stories.update_one({"_id": story["_id"]}, {"$set": {"media.narrator": choice}})
    print(f"[pipeline] narrator for {story['_id']}: {choice}", flush=True)
    return choice


async def _voice_cast(story: dict, channel: dict):
    """The video's narrator + character voices (channel.narrator_rotation, owner 2026-11-21) — None on channels
    without a rotation (they keep their single channel voice)."""
    from services import voice_cast
    if not voice_cast.enabled(channel) or (story.get("mode") or "") == "stitch":
        return None
    m = story.get("media") or {}
    if not m.get("voice_cast") and any((MEDIA_ROOT / "audio" / story["_id"]).glob("[0-9][0-9].mp3")):
        return None  # narrated before the rotation existed: its remaining scenes keep that voice (one voice per video)
    return await voice_cast.ensure(story, channel)


def _voice_kwargs(ctx, chunk) -> dict:
    channel, opts = ctx["channel"], ctx["opts"]
    # a scene may carry its own voice (a character's line in a supplied screenplay: "edge:hi-IN-MadhurNeural@pitch=-12Hz,rate=-8%")
    voice = chunk.get("voice") or opts["voice_spec"]
    if ctx.get("narrator") == "local" and str(voice).startswith("edge:") and opts["lang"] in ("hi", "en"):
        from services.router import kokoro_for_edge
        voice = kokoro_for_edge(voice, opts["lang"])  # same gender as the Edge voice it stands in for
    return dict(voice=voice, speed=channel.get("voice_speed", 1.0), lang_hint=opts["lang"],
                direction=f"{chunk.get('emotion') or 'storytelling'} emotion, {chunk.get('pace') or 'medium'} pace",
                expressive=channel.get("expressive_voice", True))


def _fallback_voice(spec: str, lang: str) -> str:
    """A different engine for a narration that failed voice QC (same gender where the spec tells it)."""
    from services.router import EDGE_VOICES, kokoro_for_edge
    if spec.startswith("edge:"):
        return kokoro_for_edge(spec, lang) if lang in ("hi", "en") else ""
    edge = EDGE_VOICES.get(lang) or []
    if not edge:
        return ""
    male = ":hm_" in spec or ":am_" in spec or ":bm_" in spec
    return f"edge:{edge[1] if male and len(edge) > 1 else edge[0]}"


def _audio_ok(p) -> bool:
    """A real narration file: an empty mp3 left by a stalled voice engine (Kokoro, 2026-11-04) was reused as "already
    voiced" and failed Chand Sadagar's render in ffmpeg (2026-11-07). A bad file is removed so the scene is re-voiced."""
    p = Path(p)
    if not p.exists():
        return False
    try:
        if p.stat().st_size > 1024 and media.ffprobe_duration(p) > 0.2:
            return True
    except Exception:
        pass
    p.unlink(missing_ok=True)
    print(f"[pipeline] removed broken narration {p} — it will be voiced again", flush=True)
    return False


async def _synthesize(ctx, chunk, aud: Path) -> float:
    """TTS + narration QC: Whisper must hear the script (services/voice_qc); one re-voice with another engine if not."""
    from services import voice_qc
    if ctx.get("cast"):  # a channel with a narrator rotation: the video's voice cast (services/voice_cast)
        from services import voice_cast
        return await voice_cast.synthesize(ctx, chunk, aud)
    kw = _voice_kwargs(ctx, chunk)
    text, voice, speed = chunk.get("voiceover", ""), kw.pop("voice"), kw.pop("speed")
    dur = await media.synthesize_voice(text, voice, speed, aud, **kw)
    lang = ctx["opts"].get("lang") or "hi"
    qc = await voice_qc.check(aud, lang, text)
    if not qc.get("ok"):
        alt = _fallback_voice(voice, lang)
        print(f"[pipeline] narration QC failed for {aud.name} ({qc.get('ratio')}: heard {qc.get('heard', '')[:80]!r})"
              + (f" — re-voicing with {alt}" if alt else ""), flush=True)
        if alt:
            tmp = aud.with_name(f"{aud.stem}.alt{aud.suffix}")
            d2 = await media.synthesize_voice(text, alt, speed, tmp, **kw)
            qc2 = await voice_qc.check(tmp, lang, text)
            if qc2.get("ratio", 0) > qc.get("ratio", 0):
                tmp.replace(aud)
                for side in aud.parent.glob(f"{tmp.name}.*"):
                    side.replace(aud.parent / side.name.replace(tmp.name, aud.name))
                dur, qc = d2, {**qc2, "revoiced_with": alt, "first_ratio": qc.get("ratio")}
            else:
                tmp.unlink(missing_ok=True)
    if aud.stem.isdigit():  # skipped checks are recorded too: the final gate blocks on them
        await db.stories.update_one({"_id": ctx["story_id"]}, {"$set": {f"media.voice_qc.{int(aud.stem)}": qc}})
    return dur


async def _caption(ctx, i, text, aud, dur, offset=0.0):
    W, H = media.canvas()
    return await asyncio.to_thread(captions.build, text, aud, dur, MEDIA_ROOT / "tmp" / f"{ctx['story_id']}-cap-{i:02d}",
                                   ctx["opts"]["captions"], W, H, offset)


def _fx_mood(ctx, chunk) -> str:
    if ctx["opts"].get("fx") == "none":
        return "none"
    return chunk.get("music_mood") or ctx["channel"].get("music_mood") or "devotional"


async def _stock_visual(ctx, i, chunk, frame: Path, dur: float):
    """Stock mode: pick (or reuse) a stock clip for scene i and keep a still of it as the scene frame. Returns the pick
    ({} when nothing matched; the scene then falls back to a stock photo / generated still)."""
    from services import stock

    picks = ctx["stock_picks"]
    prev = picks.get(str(i)) or {}
    W, H = media.canvas()
    if prev.get("path") and Path(prev["path"]).exists() and frame.exists() and \
            prev.get("orient", "portrait") == stock._orientation(W, H):
        return prev
    queries = (ctx.get("stock_queries") or {}).get(i) or []
    pick = await stock.fetch_clip(queries, W, H, dur, ctx["stock_used"])
    if pick:
        frame.parent.mkdir(parents=True, exist_ok=True)
        await media.run_ffmpeg("ffmpeg", "-y", "-ss", f"{min(1.0, max(0.0, pick['duration'] / 3)):.2f}", "-i", pick["path"],
                               "-frames:v", "1", str(frame))
        picks[str(i)] = pick
    return pick


async def _render_still(ctx, i, chunk, frame, aud, cap, clip, dur, hook_card=None, silence_pad=0.0, rate_mult=1.0):
    """Segment clip for a scene that is not an AI clip: stock footage, parallax living still, or Ken Burns."""
    from services import motion

    opts = ctx["opts"]
    vv = float(ctx["channel"].get("voice_volume") or 1.0)
    pick = (ctx.get("stock_picks") or {}).get(str(i)) if ctx["mode"] == "stock" else None
    if pick and Path(pick.get("path", "")).exists():
        await media.compose_ai_clip(Path(pick["path"]), aud, cap, clip, dur, hook_card=hook_card, voice_volume=vv,
                                    fit="loop", caption_pos=opts["caption_pos"], silence_pad=silence_pad)
        return "stock"
    if opts["motion"] == "parallax":
        W, H = media.canvas()
        raw = MEDIA_ROOT / "tmp" / f"{ctx['story_id']}-px-{i:02d}.mp4"
        try:
            plate = await asyncio.to_thread(media.plate_for, frame)
            await motion.parallax_clip(plate, raw, dur + 0.1, W, H, camera=shots.kenburns(chunk.get("camera")),
                                       fx=_fx_mood(ctx, chunk), seed=i)
            await media.compose_ai_clip(raw, aud, cap, clip, dur, hook_card=hook_card, voice_volume=vv, fit="hold",
                                        caption_pos=opts["caption_pos"], silence_pad=silence_pad)
            return "parallax"
        except Exception as e:
            print(f"[pipeline] scene {i + 1} parallax failed, Ken Burns instead: {str(e)[:200]}", flush=True)
        finally:
            raw.unlink(missing_ok=True)
    await media.make_segment_clip(frame, aud, cap, clip, shots.kenburns(chunk.get("camera")), dur, rate_mult=rate_mult,
                                  hook_card=hook_card, silence_pad=silence_pad, voice_volume=vv,
                                  caption_pos=opts["caption_pos"])
    return "kenburns"


async def _ai_frame(ctx, i, chunk, frame):
    from services import router

    aid = ctx["story_id"]
    marker = frame.with_suffix(".redraw")
    if marker.exists():
        # a scene whose text changed after the video was drawn (improvement round, revert, edit): the studio stills
        # batch is per 24 scenes and a changed text makes it redraw ALL of them (Vishala 2026-11-13: 24 scenes drawn
        # for one) — this scene alone, fresh from the cast portraits
        from services import studio_repair
        ids = chunk.get("cast") or []
        cast_chars = [c for c in ctx["story"].get("characters") or [] if c.get("id") in ids]
        refs = [studio_repair.portrait(aid, c.get("id"), ctx["story"]) for c in cast_chars]
        if cast_chars and all(refs) and studio_repair.available():
            try:
                img = await studio_repair.scene(aid, i, refs, _repair_prompts(ctx, i, chunk, cast_chars),
                                                seed=int(time.time()) % 90000 + 17 * i)
                frame.write_bytes(Path(img).read_bytes())
                marker.unlink(missing_ok=True)
                await _save_cost(aid, "image", media.IMAGE_PRICE)
                print(f"[pipeline] scene {i + 1} of {aid}: redrawn alone (text changed), not its studio batch", flush=True)
                return {"provider": "studio_repair_scene"}
            except Exception as e:
                print(f"[pipeline] single-scene redraw of {i + 1} failed, studio batch instead: {str(e)[:160]}", flush=True)
    if (ctx["story"].get("script") or {}).get("history"):
        from services import history_render
        prompt = history_render.painting_prompt(ctx, chunk)
        res = await router.image(prompt, frame, ref_image=ctx["char_path"], session=f"frame-{aid}-{i}",
                                 query_hint=chunk.get("visual") or "", require_reference=bool(ctx["char_path"]),
                                 quality_required=True, segment_index=i)
        if res.get("provider") not in ("procedural",):
            await _save_cost(aid, "image", media.IMAGE_PRICE)
        return res
    res = await router.image(
        f"STRICT CONTINUITY LOCK — copy every visible recurring character from the attached reference image and this bible exactly: {ctx['anchor']} "
        f"ART DIRECTION LOCK: {ctx['style']}. "
        f"SCENE FOR THIS SEGMENT: {shots.with_shot(chunk, chunk.get('video_prompt', chunk.get('visual', '')))}. "
        f"{scene_direction.direction(ctx['story'], chunk)} "
        "Vertical 9:16 composition, cohesive Indian miniature-painting treatment where specified, delicate linework, rich pigment, gold-leaf accents, "
        "natural anatomy and hands, expressive faces, layered depth, cinematic lighting, highly detailed, no text, no watermark. "
        "Do not redesign faces, clothing, palette, architecture, or illustration medium.",
        frame, ref_image=ctx["char_path"], session=f"frame-{aid}-{i}",
        query_hint=chunk.get("video_prompt") or chunk.get("visual") or "",
        require_reference=bool(ctx["char_path"]), quality_required=True, segment_index=i)
    if res.get("provider") not in ("procedural",):
        await _save_cost(aid, "image", media.IMAGE_PRICE)
    elif await _library_background(ctx, i, chunk, frame):
        res = {**res, "provider": "asset_library"}
    return res


async def _library_background(ctx, i, chunk, frame: Path) -> bool:
    """Every image engine failed: a matching asset-library background (story's art style) beats a procedural card."""
    from services import assets
    style = (ctx["story"].get("render") or {}).get("art_style") or "painterly_cinematic"
    hit = assets.match_background(f"{chunk.get('visual', '')} {chunk.get('video_prompt', '')}", style)
    if not hit:
        return False
    doc = await db.assets.find_one({"style": style, "category": hit[0], "slug": hit[1]}) or \
        await db.assets.find_one({"category": hit[0], "slug": hit[1]})
    if not doc or not Path(doc["path"]).is_file():
        return False
    from PIL import Image
    with Image.open(doc["path"]) as im:
        im.convert("RGB").save(frame)
    print(f"[pipeline] scene {i + 1}: image engines failed — using library background {doc['_id']}", flush=True)
    return True


async def _render_segment(ctx, i, chunk, audio_urls, frame_urls, sem, setp, job_id):
    from job_queue import is_cancelled, JobCancelled

    aid = ctx["story_id"]
    chunks = ctx["chunks"]
    async with sem:
        if job_id and is_cancelled(job_id):
            raise JobCancelled()
        audio_dir = MEDIA_ROOT / "audio" / aid
        aud = audio_dir / f"{i:02d}.mp3"
        frame = MEDIA_ROOT / "frames" / aid / f"{i:02d}.png"

        # Voice (CPU, via asyncio.to_thread inside synthesize_voice) and the image
        # (GPU, serialized process-wide by studio_local's _GLOBAL lock) don't depend
        # on each other — the image prompt is built from the chunk text, not the
        # rendered audio. Run them concurrently instead of one-after-the-other so a
        # CPU-busy TTS pass overlaps with GPU-busy image generation instead of
        # stacking their wall-clock costs.
        async def _voice():
            if _audio_ok(aud):
                return media.ffprobe_duration(aud)
            d = await _synthesize(ctx, chunk, aud)
            await _save_cost(aid, "tts", media.tts_cost(chunk.get("voiceover", "")))
            budget = ctx.get("seg_budget", 0.0)
            if budget:  # gently speed narration so the video hits its target length
                d = await media.fit_audio_to_budget(aud, budget)
            return d

        async def _image():
            if frame.exists() or ctx["mode"] == "stock":  # stock scenes are picked once the narration length is known
                return None
            if chunk.get("scene_kind") in ("map", "photo"):  # Ages of India: an accurate map / a real photograph
                from services import history_render
                if await history_render.frame(ctx, i, chunk, frame):
                    return {"provider": f"history_{chunk['scene_kind']}"}
            return await _ai_frame(ctx, i, chunk, frame)

        adur, _img_res = await asyncio.gather(_voice(), _image())
        dur = max(6.0, min(16.0, adur + 0.6))
        if ctx["mode"] == "stock" and not await _stock_visual(ctx, i, chunk, frame, dur) and not frame.exists():
            from services import pexels
            if not await pexels.fetch_photo(chunk.get("video_prompt") or chunk.get("visual") or "", frame):
                await _ai_frame(ctx, i, chunk, frame)

        if ctx["mode"] != "stock" and chunk.get("scene_kind") in ("map", "photo") and frame.exists() \
                and not chunk.get("history_fallback"):
            # a drawn map / a licensed photograph has no story characters to check (tourists in a temple photo are
            # not "extra figures")
            ctx["frame_qc"][str(i)] = {"ok": True, "issues": [], "advisory": [], "attempts": 0,
                                       "actions": [f"{chunk['scene_kind']} scene — no character check"]}
            await db.stories.update_one({"_id": aid}, {"$set": {f"media.frame_qc.{i}": ctx["frame_qc"][str(i)]}})
        elif ctx["mode"] != "stock":
            async def _qc_note(_p, text):
                await set_story_async(aid, stage=text)
            ctx["frame_qc"][str(i)] = await frame_gate(ctx, i, chunk, frame, setp=_qc_note)
            if ctx["frame_qc"][str(i)].get("ok", True):
                await _dailies(ctx, i, chunk, frame, _qc_note)
        clip = MEDIA_ROOT / "clips" / aid / f"{i:02d}.mp4"
        if clip.exists():
            audio_urls.append((i, f"/api/media/audio/{aid}/{i:02d}.mp3"))
            frame_urls.append((i, f"/api/media/frames/{aid}/{i:02d}.png"))
            await setp(8 + int((i + 1) / len(chunks) * 50), f"Segments {i + 1}/{len(chunks)} (cached)")
            return
        silence_pad = 0.0
        if ctx["editor"].get("silence_before_index") == i:
            silence_pad = 0.6
        cap = await _caption(ctx, i, chunk.get("voiceover", ""), aud, dur + silence_pad, offset=silence_pad)
        rate_mult = {"climax": 1.7, "action": 1.4, "twist": 1.2, "hook": 1.15}.get(chunk.get("beat"), 1.0)
        hook_card = None
        # the hook card repeated scene 1's narration in a top band while the captions showed the same words below
        # (owner review 2026-11-21: two text bands, the top one cut off) — only on a channel that asks for it
        if i == 0 and ctx["channel"].get("hook_card"):
            hook_card = await asyncio.to_thread(
                media.render_hook_card, chunks[0].get("voiceover", ""),
                MEDIA_ROOT / "tmp" / f"{aid}-hook.png")
        _voice_volume = float(ctx["channel"].get("voice_volume") or 1.0)
        audio_urls.append((i, f"/api/media/audio/{aid}/{i:02d}.mp3"))
        frame_urls.append((i, f"/api/media/frames/{aid}/{i:02d}.png"))
        span = ctx.get("seg_span", 50)
        if i in ctx.get("clip_plan", ()):
            # Animated after every still exists (_render_clips), so FLUX and Wan never compete for the GPU.
            ctx["deferred"].append(dict(index=i, chunk=chunk, frame=frame, aud=aud, cap=cap, clip=clip,
                                        dur=dur + silence_pad, hook_card=hook_card, silence_pad=silence_pad,
                                        voice_volume=_voice_volume, rate_mult=rate_mult))
            await setp(8 + int((i + 1) / len(chunks) * span), f"Segments {i + 1}/{len(chunks)} (clip queued)")
            return
        how = await _render_still(ctx, i, chunk, frame, aud, cap, clip, dur + silence_pad, hook_card=hook_card,
                                  silence_pad=silence_pad, rate_mult=rate_mult)
        await setp(8 + int((i + 1) / len(chunks) * span), f"Segments {i + 1}/{len(chunks)}"
                   + ("" if how == "kenburns" else f" ({how})"))


def _segment_concurrency() -> int:
    try:
        return max(1, int(os.environ.get("SEGMENT_CONCURRENCY", "2")))
    except ValueError:
        return 2


async def _render_all_segments(ctx, setp, job_id):
    from job_queue import is_cancelled, JobCancelled

    audio_urls, frame_urls = [], []
    sem = asyncio.Semaphore(_segment_concurrency())
    # the story's stage follows the drawing (2026-10-26: Yayati sat on "Character sheet" for hours of stills, which the
    # story page shows as the Script step — it looked like it was still being scripted)
    n, done = len(ctx["chunks"]), [0]
    await set_story_async(ctx["story_id"], stage=f"Segments 0/{n} · voices & stills")

    async def one(i, c):
        await _render_segment(ctx, i, c, audio_urls, frame_urls, sem, setp, job_id)
        done[0] += 1
        await set_story_async(ctx["story_id"], stage=f"Segments {done[0]}/{n} · voices & stills")
    await asyncio.gather(*[one(i, c) for i, c in enumerate(ctx["chunks"])])
    if job_id and is_cancelled(job_id):
        raise JobCancelled()
    return audio_urls, frame_urls


# ---------- clip mode ----------
CLIP_BEAT_RANK = {"hook": 0, "climax": 1, "twist": 2, "action": 3}
MAX_CLIP_TAKES = 2  # studio rule: bounded takes per scene, then fall back


def motion_reference(story: dict, chunk: dict):
    """The scene's uploaded motion-reference video (roadmap #10), when the studio engine can use it."""
    ref = chunk.get("motion_ref")
    if not ref or clip_engine(story) != "studio":
        return None
    p = MEDIA_ROOT / "motion_refs" / story["_id"] / Path(str(ref)).name
    return p if p.exists() else None


def clip_plan(story: dict, chunks: list) -> list:
    """Scene indices to animate. full = every scene; mix = hook + key beats + ending (MIX_MAX_CLIPS, default 4)."""
    if (story.get("mode") or "slide") != "clip" or not chunks:
        return []
    n = len(chunks)
    chosen = [i for i in (story.get("clip_scenes") or []) if isinstance(i, int) and 0 <= i < n]
    driven = [i for i in range(n) if chunks[i].get("motion_ref")]  # a motion reference always animates its scene
    if (story.get("script") or {}).get("history"):
        selected = chosen or [i for i, chunk in enumerate(chunks) if chunk.get("animate")]
        return sorted(i for i in set(selected + driven) if chunks[i].get("scene_kind") == "painting")
    if chosen:  # the owner picked exactly which scenes to animate
        return sorted(set(chosen) | set(driven))
    if (story.get("clip_coverage") or "mix") == "full":
        return list(range(n))
    # short videos: MIX_MAX_CLIPS (4) as before; long ones (3-4 min, ~21 scenes): about a third of the scenes
    share = float(os.environ.get("MIX_CLIP_SHARE", "0.33")) if n <= 24 else float(os.environ.get("MIX_CLIP_SHARE_LONG", "0.25"))
    cap = max(1, int(os.environ.get("MIX_MAX_CLIPS", "4")), round(n * share))  # 4-10 min videos: a quarter animated
    if n > 24:  # at most 10 clips (owner's choice for the Kapila series): 45-57-scene videos planned 11-14 clips at
        cap = min(cap, int(os.environ.get("MAX_CLIPS_LONG", "10")))  # ~20 GPU-min each (2026-11-11 throughput)
    beat = lambda i: (chunks[i].get("beat") or "").lower()
    key_beats = sorted((i for i in range(1, n - 1) if beat(i) in CLIP_BEAT_RANK), key=lambda i: (CLIP_BEAT_RANK[beat(i)], i))
    picks = [0] + ([n - 1] if n > 1 else []) + key_beats   # hook and ending always, then climax > twist > action
    chosen = list(dict.fromkeys(picks))[:cap]
    if len(chosen) < cap:  # spread the rest evenly, so a long video never sits on stills for long
        step = n / (cap - len(chosen) + 1)
        for k in range(1, cap - len(chosen) + 1):
            j = min(n - 1, round(k * step))
            while j in chosen and j < n - 1:
                j += 1
            if j not in chosen:
                chosen.append(j)
    return sorted(set(chosen[:cap]) | set(driven))


async def pending_clip_scenes(story: dict) -> list:
    """Planned clip scenes that a render would actually animate (no cached segment clip, or settings changed)."""
    chunks = render_chunks(story)
    plan = clip_plan(story, chunks)
    if not plan:
        return []
    try:
        channel = await _load_channel(story)
    except Exception:
        channel = {}
    opts = render_opts.resolve(story, channel)
    prev = story.get("render_state") or {}
    stale = any(prev.get(k) and prev[k] != render_opts.signature(opts, *keys)
                for k, keys in (("clip", render_opts.CLIP_KEYS), ("voice", render_opts.VOICE_KEYS),
                                ("visual", render_opts.VISUAL_KEYS)))
    clips = MEDIA_ROOT / "clips" / story["_id"]
    reused = set((story.get("media") or {}).get("reuse_raw") or [])
    return [i for i in plan if i not in reused and (stale or not (clips / f"{i:02d}.mp4").exists())]


def clip_engine(story: dict) -> str:
    return story.get("clip_engine") if story.get("clip_engine") in CLIP_ENGINES else "studio"


# Cameras that never reveal off-frame space. Pans let Wan2.2-A14B invent people/props at the revealed edge
# (A/B 2026-10-19, scene "Kartikeya mounts the peacock": a new woman holding a rat walked in on pan_left).
NO_REVEAL_CAMERA = {c: ("static" if c == "zoom_out" else "zoom_in") for c in shots.REVEALING}


def motion_prompt(chunk: dict, style: str, no_reveal: bool = False, story: dict = None) -> str:
    """MOTION-only prompt: the approved still is frame 0, so characters are never re-described (that causes drift)."""
    action = str(chunk.get("video_prompt") or chunk.get("visual") or "").strip()[:600]
    camera = chunk.get("camera") or ""
    if no_reveal:
        camera = NO_REVEAL_CAMERA.get(camera, camera)
    cam = shots.clip_wording(camera)
    if no_reveal:
        cam += " that keeps the whole original frame in view; nothing enters from outside the frame"
    return (f"Animate this exact scene: {action}. Clearly visible, natural movement at real-life speed - breathing, blinking, expressive gestures, "
            f"hair and cloth stirring, ambient light and particles - with {cam}. Keep every character's face, body, costume "
            f"and colours exactly as in the first frame; keep the setting, lighting and {style[:160]} art style unchanged. "
            + (scene_direction.invariants(story, chunk) + " " if story else "")
            + "No new characters, no morphing, no text, no watermark.")


async def grounded_motion_prompt(chunk: dict, frame: Path, style: str, no_reveal: bool = False, line: str = "",
                                 part: str = "", story: dict = None) -> str:
    """Motion prompt written by the local vision model FROM THE APPROVED FRAME (services/vision_qc.motion): only what
    the still contains, one clear fluid main action. Scene text often names off-frame characters and stronger clip
    models obey it (A/B 2026-10-19: the 14B invented "Ganesha with his mouse" in a Kartikeya-only frame).
    Cached beside the frame; falls back to the text-only prompt when the vision model is unavailable."""
    from services import vision_qc

    base = motion_prompt(chunk, style, no_reveal=no_reveal, story=story)
    scene = str(chunk.get("video_prompt") or chunk.get("visual") or "").strip()[:800]
    cache = Path(f"{frame}.motion.json")
    key = hashlib.sha1(f"{vision_qc.VERSION}|{scene}|{line}|{part}|{frame.stat().st_mtime if frame.exists() else 0}".encode()).hexdigest()
    motion = ""
    try:
        cached = json.loads(cache.read_text())
        if cached.get("key") == key:
            motion = cached.get("motion", "")
    except (OSError, ValueError):
        pass
    if not motion and vision_qc.enabled() and frame.exists():
        try:
            out = await vision_qc.motion(scene, frame, line=line, part=part)
            motion = str(out.get("motion") or "").strip()[:600]
            if motion:
                cache.write_text(json.dumps({"key": key, "motion": motion, "visible": out.get("visible", [])}, ensure_ascii=False))
        except Exception as e:
            print(f"[pipeline] vision motion prompt unavailable ({str(e)[:140]}); using the scene text", flush=True)
    if not motion:
        return base
    # same camera / identity / style locks as the text prompt, with the action replaced by what is actually visible
    return base.replace(base[base.index("Animate this exact scene: "):base.index(". Clearly visible, natural movement")],
                        f"Animate this exact scene: {motion.rstrip('.')}", 1)


# ---------- character-consistency gate for scene stills ----------
FRAME_QC_RETRIES = int(os.environ.get("FRAME_QC_RETRIES", "1"))  # 2026-10-21: bounded (was 3)
# "generic": the studio's standard regeneration text, which it handles deterministically (a fresh composition, no LLM).
# "specific": our correction text, which the studio turns into an edit through its CPU director LLM — that step timed
# out (240 s) on every attempt while other projects loaded the shared CPU (2026-10-19/20), so it is opt-in.
QC_REGEN_MODE = os.environ.get("STUDIO_QC_REGEN_MODE", "generic").strip().lower()


def _qc_feedback(story: dict, issues: list) -> str:
    from services import vision_qc
    heads = {}
    for c in story.get("characters") or []:
        heads.setdefault(vision_qc.character_head(c), []).append(c.get("name") or c.get("id"))
    rule = "; ".join(f"{', '.join(n)}: {'HUMAN face and head (no trunk, no animal features)' if k == 'human' else f'{k} head'}"
                     for k, n in heads.items())
    return ("Regenerate this scene from scratch. The previous image had a character-identity error: " + " | ".join(issues)
            + f". Heads must follow the character bible exactly: {rule}. Every character appears at most once and keeps "
              "its own face, skin tone, costume and attributes; never give one character another character's features.")


async def _dailies(ctx, i, chunk, frame: Path, note=None):
    """Director's dailies (services/director): does the approved still show the storyboarded moment? At most one
    directed re-render per scene and director.fix_budget() per video; the re-render must pass character QC, otherwise
    the previous still (and its QC result) is restored — the director can only improve a scene, never break it."""
    from services import director, studio_repair
    if not director.enabled() or not chunk.get("storyboard"):
        return
    n_scenes = len(ctx.get("chunks") or []) or 1
    used = ctx.setdefault("director_fixes", 0)
    # a still the director already reviewed (or fixed) is not reviewed again after a restart: the verdict is kept
    # beside the image, keyed by its bytes (a changed image is reviewed afresh)
    dsidecar = frame.with_name(f"{frame.name}.dailies.json")
    key = hashlib.sha1(frame.read_bytes()).hexdigest()
    try:
        if json.loads(dsidecar.read_text()).get("key") == key:
            return
    except (OSError, ValueError):
        pass
    review = await director.review_still(ctx["story"], chunk, frame)
    entry = {"review": review, "fixed": False}
    if not review.get("ok", True) and used < director.fix_budget(n_scenes) and studio_repair.available():
        ctx["director_fixes"] = used + 1
        if note:
            await note(None, f"Director: scene {i + 1} does not show the planned moment — one directed edit")
        story = ctx["story"]
        cast = scene_direction.cast_chars(story, chunk)
        portraits = [p for p in (studio_repair.portrait(story["_id"], c.get("id"), story) for c in cast) if p]
        # an instruction EDIT of the approved still (faces, costumes, setting and style kept; the cast portraits are
        # identity references), not a redraw from scratch (owner 2026-10-22: correct only to the extent required)
        event = (chunk.get("storyboard") or {}).get("event") or chunk.get("video_prompt") or ""
        prompt = (f"{ctx['style']}. Edit this picture so that it shows: {str(event)[:500]}. Change only what is needed "
                  f"for that: {'; '.join(review.get('problems') or [])}. Keep every character's face, age, skin, hair, "
                  "costume and held objects exactly as in the reference portraits, keep the setting, lighting and painting "
                  f"style, add nobody. {scene_direction.direction(story, chunk)}")[:2900]
        backup = frame.with_name(f"{frame.stem}.dailies_prev{frame.suffix}")
        shutil.copyfile(frame, backup)
        prev_qc = ctx["frame_qc"].get(str(i))
        try:
            seed = int(hashlib.sha256(f"{story['_id']}:{i}:dailies".encode()).hexdigest()[:8], 16)
            img = await studio_repair.edit(story["_id"], i, frame, prompt, seed, portraits=portraits)
            shutil.copyfile(img, frame)
            for side in frame.parent.glob(f"{frame.name}.*.json"):
                side.unlink(missing_ok=True)
            gate = await frame_gate(ctx, i, chunk, frame)
            if gate.get("ok", True):
                ctx["frame_qc"][str(i)] = gate
                entry.update(fixed=True, after=await director.review_still(story, chunk, frame))
            else:
                shutil.copyfile(backup, frame)  # the re-render broke character QC: keep the approved still
                ctx["frame_qc"][str(i)] = prev_qc
                entry["reverted"] = "re-render failed character QC"
        except Exception as e:
            shutil.copyfile(backup, frame)
            ctx["frame_qc"][str(i)] = prev_qc
            entry["reverted"] = f"re-render failed: {str(e)[:120]}"
    await db.stories.update_one({"_id": ctx["story_id"]}, {"$set": {f"media.dailies.{i}": entry}})
    try:
        dsidecar.write_text(json.dumps({"key": hashlib.sha1(frame.read_bytes()).hexdigest(), "entry": entry}, default=str))
    except OSError:
        pass


async def _regenerate_frame(ctx, i, chunk, frame: Path, feedback: str, attempt: int):
    """Fresh image for scene i through the image engine's regenerate path (studio: a new revision with feedback)."""
    from services.generation import generation_context

    gen_ctx = generation_context.get()
    saved = {k: gen_ctx.get(k) for k in ("regenerate", "feedback", "job_id")}
    request = f"{saved['job_id'] or 'adhoc-' + ctx['story_id']}:qc{attempt}"
    if QC_REGEN_MODE == "specific":
        # distinct text per attempt: the studio caches director decisions by their exact input, and a failed attempt
        # stays cached as RUNNING, which would block an identical retry
        gen_ctx["feedback"] = f"{feedback} (QC regeneration attempt {attempt}, request {request})"
    else:
        gen_ctx["feedback"] = ""  # empty -> studio_local sends its standard text -> deterministic fresh composition
    gen_ctx["regenerate"] = i
    gen_ctx["job_id"] = request  # one studio revision per attempt
    fresh = frame.with_name(f"{frame.stem}.regen{frame.suffix}")
    from services import vision_qc
    await vision_qc.release_gpu()  # the studio's director step refuses to run while any Ollama model is in VRAM
    try:
        # never delete the current image before a replacement exists: a failed regeneration keeps the old one
        await _ai_frame(ctx, i, {**chunk, "video_prompt": f"{chunk.get('video_prompt') or chunk.get('visual') or ''} "
                                                         f"{feedback}"[:2500]}, fresh)
        if not fresh.exists() or fresh.stat().st_size < 1000:
            raise RuntimeError("image engine returned no image")
        fresh.replace(frame)
    finally:
        fresh.unlink(missing_ok=True)
        for k, v in saved.items():
            if v is None:
                gen_ctx.pop(k, None)
            else:
                gen_ctx[k] = v


HEAD_REPAIRS = int(os.environ.get("FRAME_QC_HEAD_REPAIRS", "1"))  # 2026-10-21: bounded (was 2)
# owner 2026-10-28: a rebuild escalates to larger models, never back down — every whole-scene redraw after the first
# still (FLUX.2 klein 4B) is Qwen-Image-Edit 20B with each cast portrait; the 2nd one after the scene text was rewritten
# by the larger writer (frame_text.REPAIR_MODEL), the 3rd with a new seed. The 4B "fresh composition" is only the
# fallback when the 20B tool is unavailable (it used to run 3 more times after the 20B had failed).
SCENE_RERENDERS = int(os.environ.get("FRAME_QC_SCENE_RERENDERS", "3"))


def _clause_cut(text: str, limit: int) -> str:
    """At most `limit` characters, cut at the last clause boundary — never mid-word ("lower left ha", 2026-11-12)."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    k = max(cut.rfind(","), cut.rfind(";"), cut.rfind("."))
    return (cut[:k] if k > limit // 2 else cut.rsplit(" ", 1)[0]).rstrip(" ,;")


def _fix_lines(chunk, cast_chars: list, issues: list) -> str:
    """What the previous picture got wrong, said as what the new one must be (2026-11-12: the redraws were never told
    the defect; positive wording, no animal words — naming them invites them)."""
    text = " ".join(str(x) for x in issues or [])
    if not text:
        return ""
    names = [c.get("name") for c in cast_chars]
    out = []
    if re.search(r"extra|duplicat|appears \d+ times|head", text):
        out.append(f"FIX: the whole picture contains exactly {len(names)} figure{'s' if len(names) != 1 else ''} — "
                   f"{', '.join(names)} — each shown once; everything else is setting and sky, with nothing else alive in it.")
    if re.search(r"arm", text):
        out.append("FIX: every figure has exactly the number of arms its description gives, all attached naturally.")
    shot = str(chunk.get("image_prompt") or chunk.get("visual") or "").lower()
    if "close-up" in shot or "close up" in shot:
        out.append(f"FIX: a true close-up — {names[0] if names else 'the subject'} fills the frame from the chest up.")
    return " ".join(out)


def _repair_prompts(ctx, i, chunk, cast_chars: list, issues: list = None) -> str:
    """Contrasting full-scene prompt: one reference per character in order, identity anchors, positions, and (issues)
    what the previous picture got wrong, as what the new one must be."""
    from services import studio_repair, vision_qc
    story = ctx["story"]
    style = ctx["style"]
    order = "; ".join(f"{n + 1} = {c.get('name')}" for n, c in enumerate(cast_chars))
    kinds = {}
    for c in cast_chars:
        k = vision_qc.character_head(c)
        if k != "human":
            kinds.setdefault(k, []).append(c.get("name"))
    heads = " ".join(f"Exactly {len(n)} {k}-headed figure(s): {', '.join(n)}; every other figure has a human face."
                     for k, n in kinds.items())
    if chunk.get("frame_text") and chunk.get("image_prompt"):
        # the one-moment still text (services/frame_text): the clip text it replaces described several moments and the
        # re-render drew them all again (calibration 2026-10-24)
        scene, where = str(chunk["image_prompt"]), "Each figure appears exactly once, placed as the scene describes."
    else:
        scene = studio_repair.scene_text(ctx["story_id"], i, str(chunk.get("video_prompt") or chunk.get("visual") or ""))
        where = (f"Positions, left to right: {', '.join(c.get('name') for c in cast_chars)} — standing apart, not "
                 "overlapping, each figure fully visible.")
    return (f"{style}\nCreate ONE full-frame scene. The reference images are, in order: {order}. Each reference shows ONE "
            "character: copy each character's face, costume and proportions ONLY from its own reference, never from another.\n"
            + "\n".join(f"{c.get('name')}: {_clause_cut(str(c.get('description', '')), 400)} {vision_qc.identity_anchor(story, c)}."
                         for c in cast_chars)
            + f"\n{heads}\n{where} "
            # a crowd the scene asks for is drawn small and distant — "Nobody else" here fought the scene text on every
            # crowd scene (Yayati 41: "cheering people" vs "Nobody else", four redraws, 2026-10-26)
            + ("Background people stay small and distant, every one with a different face from the named characters."
               if scene_direction.allows_extras(chunk, story) else "Nobody else in the picture.")
            + "\nSCENE: " + scene
            + ("\n" + _fix_lines(chunk, cast_chars, issues) if issues and not scene_direction.allows_extras(chunk, story) else ""))


def _safe_prompt(ctx, chunk, c: dict) -> str:
    """Last rung: a medium close-up of the scene's main character alone — the composition the stills bench drew clean
    almost every time (2026-10-24). Less staging, but never an extra, duplicated or collaged figure."""
    from services import vision_qc
    # only the emotion: the scene text brought its runners and crowds back into the safe shot (bench scene 8)
    mood = re.sub(r"[^\w ,-]", "", str(chunk.get("emotion") or "intense"))[:40]
    return (f"{ctx['style']}\nMedium close-up of {c.get('name')} alone, from the chest up, one single figure in one "
            f"single image: {_clause_cut(str(c.get('description', '')), 300)} {vision_qc.identity_anchor(ctx['story'], c)}. "
            f"Expression: {mood}. Plain softly lit background. Nobody else in the picture, no second copy, no panels.")


async def _apply_repair(ctx, i, frame: Path, new_image: Path):
    tmp = frame.with_name(f"{frame.stem}.repair{frame.suffix}")
    tmp.write_bytes(Path(new_image).read_bytes())
    tmp.replace(frame)
    (MEDIA_ROOT / "clips" / ctx["story_id"] / f"{i:02d}.mp4").unlink(missing_ok=True)


async def frame_gate(ctx, i, chunk, frame: Path, setp=None, repair: bool = True) -> dict:
    """Check scene i's still against the character bible and repair it until it passes. Remediation ladder (owner
    request 2026-10-20), cheapest and most targeted first, re-checked after every step:
      1. targeted head repair — only the impugned character's head, re-rendered with only its own portrait and a
         contrasting identity description (the rest of the still is kept)          [FRAME_QC_HEAD_REPAIRS, default 2]
      2. contrasting full re-render — each cast portrait as its own reference, identity anchors, positions [default 1]
      3. the studio's generic fresh composition                                      [FRAME_QC_RETRIES, default 3]
    Returns {"ok", "issues", "advisory", "attempts", "actions"}; an unresolved scene blocks approval."""
    from services import studio_repair, vision_qc

    if not vision_qc.enabled() or ctx["mode"] == "stock" or not frame.exists():
        return {"ok": True, "skipped": True}
    story = ctx["story"]
    aid = ctx["story_id"]
    attempts, heads, scenes, generic, removals, actions = 0, 0, 0, 0, 0, []
    described = set()  # description repairs done for this scene ("crowd", "text") — each at most once
    best = None  # (problems, image bytes, qc): the scene ends on its best attempt, not its last (2026-11-12)

    async def say(text):
        if setp:
            await setp(None, f"Scene {i + 1}: {text}")

    while True:
        qc, err = None, None
        for wait in (0, 45, 120):  # 2026-10-22: QC was skipped (fail-open) on 6/10 scenes under CPU load — be patient
            if wait:
                await asyncio.sleep(wait)
            try:
                qc = await vision_qc.frame_check(story, chunk, frame)
                break
            except Exception as e:
                err = e
        if qc is None:
            print(f"[pipeline] frame QC unavailable for scene {i + 1}: {str(err)[:160]}", flush=True)
            return {"ok": True, "skipped": True, "error": str(err)[:200], "actions": actions}
        if best is None or len(qc["issues"]) < best[0]:
            best = (len(qc["issues"]), frame.read_bytes(), qc)
        if qc["ok"] or not repair:
            break  # repair=False: a director image edit is the owner's directed change — checked, never redrawn
        print(f"[pipeline] scene {i + 1} failed character QC ({'; '.join(qc['issues'])[:200]})", flush=True)
        budget = max(6, len(ctx.get("chunks") or []))  # per video: ~1 repair per scene on average, then stop
        if ctx.get("qc_repairs", 0) >= budget:
            actions.append(f"repair budget for this video used ({budget}) — left to the final gate")
            break
        step = None
        try:
            # ── rung 0: repair the DESCRIPTION before redrawing it (owner 2026-10-26: four redraws of the same text
            # cannot succeed — Yayati 33 asked for "beautiful women" AND "Nobody else in the picture") ──
            from services import frame_text
            crowding = any("extra or duplicated character" in str(x) or "a duplicated character appeared" in str(x)
                           for x in qc["issues"])
            cast_names = [c.get("name") for c in scene_direction.cast_chars(story, chunk)]
            wanted = frame_text.extras_named(str(chunk.get("image_prompt") or chunk.get("visual") or ""), cast_names)
            if crowding and "crowd" not in described and not chunk.get("crowd") and wanted \
                    and all("a duplicated character appeared" not in str(x) for x in qc["issues"]):
                # the text asks for these people: they are extras, not intruders — re-judge the SAME picture, no redraw
                described.add("crowd")
                chunk["crowd"] = True
                await db.stories.update_one({"_id": aid}, {"$set": {f"script.chunks.{i}.crowd": True}})
                step = f"description repair: the scene asks for {', '.join(wanted)} — background extras allowed (no redraw)"
                await say("character QC — the scene text asks for extras; re-checking the same picture")
            elif crowding and "text" not in described and studio_repair.available():
                # the text itself breeds copies or intruders (montage, contrast, a role nobody plays): rewrite the
                # one-moment still text with the review's own words, then redraw once from the NEW text
                described.add("text")
                before = chunk.get("image_prompt")
                done = await frame_text.apply(story, [chunk if k == i else {} for k in range(i + 1)], only={i},
                                              feedback="; ".join(qc["issues"])[:400])  # feedback → the larger writer
                if done and chunk.get("image_prompt") != before:
                    await db.stories.update_one({"_id": aid}, {"$set": {
                        f"script.chunks.{i}.image_prompt": chunk["image_prompt"], f"script.chunks.{i}.crowd": chunk.get("crowd"),
                        f"script.chunks.{i}.frame_text": chunk.get("frame_text")}})
                    ids = [x for x in (chunk.get("cast") or [])]
                    cast_chars = [c for c in story.get("characters") or [] if c.get("id") in ids] or story.get("characters") or []
                    refs = [studio_repair.portrait(aid, c.get("id"), story) for c in cast_chars]
                    if all(refs):
                        scenes += 1
                        step = f"description repair: still text rewritten ({chunk['image_prompt'][:80]}…) and redrawn"
                        await say("character QC — rewriting the scene's description, then redrawing it once")
                        img = await studio_repair.scene(aid, i, refs, _repair_prompts(ctx, i, chunk, cast_chars, qc["issues"]),
                                                        seed=2500 + i)
                        await _apply_repair(ctx, i, frame, img)
            # an animal (or figure) the scene's cast does not have is an EXTRA figure — removed, not "head-repaired"
            # onto a cast member (2026-11-12: Indra's head was repainted while the elephant beside him stayed)
            if step is None and (removals < 2 and studio_repair.available()  # one per extra figure, up to two
                    and any("extra or duplicated character" in str(x) or "but this scene's cast has 0" in str(x)
                            for x in qc["issues"])):
                removals += 1
                loc = await vision_qc.locate_extra(story, chunk, frame)
                if loc:
                    step = f"removed the extra figure ({loc['which']}) — rest of the still kept"
                    await say("character QC — removing the extra figure only")
                    # continue what is already around the hole — naming the story setting ("battlefield") made the
                    # fill invent fires and fallen soldiers with a visible seam (scene 3, 2026-10-22)
                    # Qwen-Image-Edit removes a figure cleanly by instruction on the whole still; its masked inpaint
                    # invented a stone wall in the hole (A/B 2026-10-23). The other figures and the setting are kept.
                    if loc.get("count", 1) > 1:
                        step = f"removed {loc['count']} extra figures in one edit ({loc['which'][:120]}) — rest of the still kept"
                    backup = frame.read_bytes()
                    img = await studio_repair.edit(aid, i, frame, (
                        f"Remove {loc.get('describe') or 'the extra figure'} completely from the picture and paint the "
                        "background where they were. Keep everything else exactly as it is: the other figures, their "
                        "faces, poses, costumes and held objects, the setting, the lighting and the painting style. Add "
                        "nothing new."), seed=3000 + i)
                    await _apply_repair(ctx, i, frame, img)
                    # a removal must leave every cast member: fewer figures than the cast means it took a real
                    # character (bench 2026-10-24: Krishna erased from his own scene and the count check approved it)
                    from services import scene_direction as _sd
                    humans = [c for c in _sd.cast_chars(story, chunk) if not _sd.is_animal(c)]
                    after = await vision_qc.frame_check(story, chunk, frame)
                    n_after = len(after.get("figures") or [])
                    if humans and n_after < len(humans):
                        frame.write_bytes(backup)
                        step = f"removal reverted — it left {n_after} figure(s) for a cast of {len(humans)}"
                        removals = 2  # do not try the same removal again; go to the re-render rungs
            if step is None and heads < HEAD_REPAIRS and studio_repair.available():
                heads += 1
                where = await vision_qc.locate_impugned(story, frame, qc.get("counts") or {})
                ref = studio_repair.portrait(aid, where["character"].get("id"), story) if where else None
                if where and ref:
                    step = f"head repair: {where['character'].get('name')}"
                    await say(f"character QC — repairing {where['character'].get('name')}'s head ({heads}/{HEAD_REPAIRS})")
                    c = where["character"]
                    prompt = (f"{ctx['style']}. Close-up detail of {c.get('name')}: {_clause_cut(str(c.get('description', '')), 400)} "
                              f"{vision_qc.identity_anchor(story, c)}. Keep the pose, hair, headwear, lighting and painting "
                              "style; blend seamlessly with the surrounding image.")
                    img = await studio_repair.head(aid, i, frame, where["box"], ref, prompt, seed=1000 * heads + i)
                    await _apply_repair(ctx, i, frame, img)
                else:
                    step = "head repair skipped (impugned figure or its portrait not found)"
            if step is None or step.startswith("head repair skipped"):
                if scenes < SCENE_RERENDERS and studio_repair.available():  # whole-scene redraw, 20B, escalating
                    scenes += 1
                    ids = [x for x in (chunk.get("cast") or [])]
                    cast_chars = [c for c in story.get("characters") or [] if c.get("id") in ids] or story.get("characters") or []
                    refs = [studio_repair.portrait(aid, c.get("id"), story) for c in cast_chars]
                    rewritten = ""
                    if all(refs) and scenes >= 2 and "text" not in described:
                        # the same text failed on the 20B too: the larger writer rewrites the moment from the review
                        described.add("text")
                        before = chunk.get("image_prompt")
                        done = await frame_text.apply(story, [chunk if k == i else {} for k in range(i + 1)], only={i},
                                                      feedback="; ".join(qc["issues"])[:400])
                        if done and chunk.get("image_prompt") != before:
                            await db.stories.update_one({"_id": aid}, {"$set": {
                                f"script.chunks.{i}.image_prompt": chunk["image_prompt"],
                                f"script.chunks.{i}.crowd": chunk.get("crowd"),
                                f"script.chunks.{i}.frame_text": chunk.get("frame_text")}})
                            rewritten = f", text rewritten by {frame_text.REPAIR_MODEL}"
                    if all(refs):
                        step = f"contrasting re-render {scenes}/{SCENE_RERENDERS} (Qwen-Image-Edit 20B{rewritten})"
                        await say(f"character QC — redrawing on the larger image model ({scenes}/{SCENE_RERENDERS})")
                        img = await studio_repair.scene(aid, i, refs, _repair_prompts(ctx, i, chunk, cast_chars, qc["issues"]),
                                                        seed=2000 * scenes + i)
                        await _apply_repair(ctx, i, frame, img)
                    else:
                        step = "contrasting re-render skipped (character portraits missing)"
                # the small model again only when the 20B could not run (never a step down after it failed)
                if (step is None or "skipped" in step) and generic < FRAME_QC_RETRIES \
                        and (not studio_repair.available() or (step and "skipped" in step)):
                    generic += 1
                    step = "fresh composition (studio)"
                    await say(f"character QC — fresh composition ({generic}/{FRAME_QC_RETRIES})")
                    await _regenerate_frame(ctx, i, chunk, frame, _qc_feedback(story, qc["issues"]), generic)
                    (MEDIA_ROOT / "clips" / aid / f"{i:02d}.mp4").unlink(missing_ok=True)
        except Exception as e:
            print(f"[pipeline] scene {i + 1} remediation '{step}' failed: {str(e)[:240]}", flush=True)
            step = f"{step} — failed: {str(e)[:120]}"
        humans = [c for c in scene_direction.cast_chars(story, chunk) if not scene_direction.is_animal(c)]
        if step is None and len(humans) > 1 and not ctx.setdefault("safe_shots", set()).__contains__(i):
            # a safe shot would drop a character the story needs (Yayati 17: Old Yayati cut from his own scene;
            # 38: Old Puru) — the scene goes to review instead (owner 2026-10-26)
            ctx["safe_shots"].add(i)
            actions.append(f"left for review: a single-character safe shot would drop "
                           f"{', '.join(c.get('name') for c in humans[1:])}")
        if step is None and len(humans) <= 1 and not ctx.setdefault("safe_shots", set()).__contains__(i) \
                and studio_repair.available():
            # ladder exhausted: never hand a failing still to the clip stage (it used to be animated and then block the
            # video at the final gate) — fall back to the safe single-character shot, once
            ids = chunk.get("cast") or []
            main = next((c for c in story.get("characters") or [] if ids and c.get("id") == ids[0]), None)
            ref = studio_repair.portrait(aid, main.get("id"), story) if main else None
            if main and ref:
                ctx["safe_shots"].add(i)
                step = f"safe shot: {main.get('name')} alone (ladder exhausted)"
                await say("character QC — safe single-character shot")
                try:
                    img = await studio_repair.scene(aid, i, [ref], _safe_prompt(ctx, chunk, main), seed=7000 + i)
                    await _apply_repair(ctx, i, frame, img)
                    chunk["safe_shot"] = main.get("id")
                except Exception as e:
                    step = f"{step} — failed: {str(e)[:120]}"
        if step is None:
            break  # ladder exhausted
        actions.append(step)
        attempts += 1
        ctx["qc_repairs"] = ctx.get("qc_repairs", 0) + 1
        print(f"[pipeline] scene {i + 1} remediation {attempts}: {step}", flush=True)
    if repair and not qc["ok"] and best and best[0] < len(qc["issues"]) and frame.read_bytes() != best[1]:
        frame.write_bytes(best[1])  # a later rung made it worse: back to the best attempt
        for side in frame.parent.glob(f"{frame.name}.*.json"):
            side.unlink(missing_ok=True)
        (MEDIA_ROOT / "clips" / aid / f"{i:02d}.mp4").unlink(missing_ok=True)
        actions.append(f"kept the best attempt ({best[0]} problem(s) instead of {len(qc['issues'])})")
        qc = best[2]
    stage = await _stage_gate(ctx, i, chunk, frame, say, actions, repair=repair) if qc["ok"] or not repair else {"ok": True}
    issues = qc["issues"] + [p["why"] for p in stage.get("problems", [])]
    if not repair:
        # owner 2026-10-27: after a director image edit the review only reports — on a test copy cast with the wrong
        # (young) Yayati, the automatic head repair pasted a young face over the correctly whitened old king
        return {"ok": True, "issues": [], "advisory": qc.get("advisory", []) + issues, "attempts": 0,
                "actions": ["director edit kept as directed (review reports only)"], "stage": stage}
    return {"ok": qc["ok"] and stage["ok"], "issues": issues,
            "advisory": qc.get("advisory", []), "attempts": attempts, "actions": actions, "stage": stage}


STAGE_REPAIRS = int(os.environ.get("STAGE_REPAIRS", "2"))


async def _stage_gate(ctx, i, chunk, frame: Path, say, actions, repair: bool = True) -> dict:
    """Life-stage check of a still (services/stage_check — face + white-beard/hair, calibrated on Yayati): a character
    drawn at the wrong age (Old Yayati with his young black beard) gets a head repair from the right stage's portrait,
    re-checked, at most STAGE_REPAIRS times. Unresolved → the scene fails like any character-QC failure."""
    from services import stage_check, studio_repair
    story, aid = ctx["story"], ctx["story_id"]
    port = lambda cid: studio_repair.portrait(aid, cid, story)
    try:
        res = await asyncio.to_thread(stage_check.check, story, chunk, frame, port)
    except Exception as e:
        return {"ok": True, "skipped": f"stage check unavailable: {str(e)[:120]}"}
    for n in range(STAGE_REPAIRS if repair else 0):
        if res["ok"] or not studio_repair.available():
            break
        prob = res["problems"][0]
        c = next((x for x in story.get("characters") or [] if x.get("id") == prob["character"]), {})
        ref = port(prob["character"])
        if not ref:
            break
        x0, y0, x1, y1 = prob["box"]
        w, h = x1 - x0, y1 - y0
        box = [x0 - 0.35 * w, y0 - 0.6 * h, x1 + 0.35 * w, y1 + 0.7 * h]  # the head with its hair and beard
        old = stage_check.stage(c) == "old"
        prompt = (f"{ctx['style']}. Close-up detail of {c.get('name')}: {_clause_cut(str(c.get('description', '')), 400)}. "
                  + ("Completely white hair, white beard and white moustache, an old face — no black hair anywhere. "
                     if old else "Young face with dark hair, no grey or white hair. ")
                  + "Keep the pose, headwear, lighting and painting style; blend seamlessly with the surrounding image.")
        await say(f"life-stage check — redrawing {c.get('name')}'s head at the right age ({n + 1}/{STAGE_REPAIRS})")
        try:
            img = await studio_repair.head(aid, i, frame, [int(v) for v in box], ref, prompt, seed=5000 + 100 * n + i)
            await _apply_repair(ctx, i, frame, img)
        except Exception as e:
            actions.append(f"life-stage repair failed: {str(e)[:120]}")
            break
        actions.append(f"life-stage repair: {prob['why']}")
        res = await asyncio.to_thread(stage_check.check, story, chunk, frame, port)
    print(f"[pipeline] scene {i + 1} stage check: {res.get('ok')} {[p['why'] for p in res.get('problems', [])]}", flush=True)
    return res


async def _clip_identity_check(story: dict, still: Path, raw: Path, i: int) -> dict:
    """Mid and last frames of a generated clip vs its approved still (services/vision_qc.clip_check)."""
    from services import vision_qc
    if not vision_qc.enabled():
        return {"ok": True, "skipped": True}
    dur = media.ffprobe_duration(raw) or 5.0
    shots = []
    for name, t in (("mid", dur * 0.5), ("last", max(0.0, dur - 0.2))):
        p = MEDIA_ROOT / "tmp" / f"{story['_id']}-idqc-{i:02d}-{name}.jpg"
        await media.run_ffmpeg("ffmpeg", "-y", "-ss", f"{t:.2f}", "-i", str(raw), "-frames:v", "1", str(p))
        shots.append(p)
    try:
        return await vision_qc.clip_check(story, still, shots)
    except Exception as e:
        print(f"[pipeline] clip character QC unavailable for scene {i + 1}: {str(e)[:160]}", flush=True)
        return {"ok": True, "skipped": True, "error": str(e)[:200]}


async def _record_clip(story_id: str, entry: dict):
    # when, by which job, and whether a render or a director re-animation made it — the AI-clips panel looked identical
    # before and after a director edit re-animated a scene; also logged to the generation diagnostics (2026-10-27)
    from services.generation import generation_context, record_event
    gctx = generation_context.get() or {}
    entry["at"] = utcnow().isoformat()
    entry["job_id"] = entry.get("job_id") or gctx.get("job_id", "")
    entry["source"] = "director" if gctx.get("job_type") == "segment_fix" else gctx.get("job_type") or "render"
    await db.stories.update_one({"_id": story_id}, {"$set": {f"media.clip_report.{entry['index']}": entry}})
    try:
        ok = entry.get("status") == "animated"
        await record_event("video", entry.get("engine") or "studio", "succeeded" if ok else "failed",
                           f"{'Director re-animation' if entry['source'] == 'director' else 'AI clip'}: {entry.get('status')}"
                           + (f" — {str(entry.get('reason'))[:200]}" if entry.get("reason") else ""),
                           segment=entry["index"], model=str(entry.get("model") or ""))
    except Exception as e:  # diagnostics never break a render
        print(f"[pipeline] clip event not recorded: {str(e)[:120]}", flush=True)


CLIP_EXTEND = os.environ.get("STUDIO_CLIP_EXTEND", "1") != "0"
CLIP_MAX_PARTS = max(1, int(os.environ.get("STUDIO_CLIP_MAX_PARTS", "3")))


def narration_parts(chunk: dict, dur: float) -> list:
    """Split the scene's narration into the consecutive motion parts that cover it. One studio take is ~5 s and the
    composer stretches at most 1.25x, so a 9 s scene used to FREEZE for its last ~3 s and the motion ignored what was
    being said (owner review of Dhundhumar, 2026-10-20). Now: ceil(dur / 6.3 s) parts, each acting out its own line."""
    from services import multishot, studio_video
    if not CLIP_EXTEND:
        return [""]
    clip_s = studio_video.settings()["frames"] / 16.0
    n = max(1, min(CLIP_MAX_PARTS, math.ceil(dur / (clip_s * 1.25))))
    text = " ".join(str(chunk.get("voiceover") or "").split())
    if n == 1 or not text:
        return [text] if n == 1 else [""] * n
    for pattern in (r"(?<=[.!?।॥])\s+", r"(?<=[.!?।॥,;:—–])\s+"):
        units = [u for u in re.split(pattern, text) if u]
        if len(units) >= n:
            return multishot._group(units, n)[:n]
    words = text.split()
    k = math.ceil(len(words) / n)
    out = [" ".join(words[j * k:(j + 1) * k]) for j in range(n)]
    return [o for o in out if o] or [text]


async def _extend_motion(story, seg, raw: Path, lines: list, style, no_reveal, take, salt, note, job_id, entry):
    """Continue the take from its last frame, one part per narration line, and join the parts into `raw` (one continuous
    shot, no reset). A failing later part keeps the parts made so far."""
    from services import studio_video
    aid, i, chunk = story["_id"], seg["index"], seg["chunk"]
    parts, n = [raw.with_name(f"{raw.stem}-p1.mp4")], len(lines)
    shutil.copyfile(raw, parts[0])
    for k in range(1, n):
        cont = MEDIA_ROOT / "tmp" / f"{aid}-cont-{i:02d}-p{k + 1}.png"
        await media.run_ffmpeg("ffmpeg", "-y", "-sseof", "-0.1", "-i", str(parts[-1]), "-frames:v", "1", "-update", "1", str(cont))
        if note:
            await note(f"Scene {i + 1}: motion part {k + 1}/{n} continues from the last frame")
        prompt = await grounded_motion_prompt(chunk, cont, style, no_reveal=no_reveal, line=lines[k], part=f"part {k + 1} of {n}",
                                              story=story)
        out = raw.with_name(f"{raw.stem}-p{k + 1}.mp4")
        seed = int(hashlib.sha256(f"{aid}:{i}:{take}:p{k + 1}{salt}".encode()).hexdigest()[:8], 16)
        try:
            res = await studio_video.generate_clip(aid, i, cont, prompt, out, take=take + 100 * k, seed=seed, note=note, job_id=job_id)
        except Exception as e:
            entry.setdefault("part_errors", []).append(f"part {k + 1}: {str(e)[:160]}")
            break
        if (res.get("qc") or {}).get("hard_fail"):
            entry.setdefault("part_errors", []).append(f"part {k + 1}: QC " + "; ".join(res["qc"]["hard_fail"])[:160])
            break
        parts.append(out)
    if len(parts) > 1:  # later parts start ON the previous last frame: drop that duplicate frame and join
        ins = sum([["-i", str(p)] for p in parts], [])
        fc = "".join(f"[{j}:v]{'trim=start_frame=1,' if j else ''}setpts=PTS-STARTPTS[v{j}];" for j in range(len(parts)))
        fc += "".join(f"[v{j}]" for j in range(len(parts))) + f"concat=n={len(parts)}:v=1:a=0[v]"
        await media.run_ffmpeg("ffmpeg", "-y", *ins, "-filter_complex", fc, "-map", "[v]", "-c:v", "libx264", "-crf", "14",
                               "-pix_fmt", "yuv420p", str(raw))
    entry["parts"] = len(parts)
    entry["lines"] = lines[:len(parts)]
    for p in parts:
        p.unlink(missing_ok=True)


async def animate_segment(story: dict, seg: dict, style: str, job_id: str = "", note=None, ctx: dict = None) -> dict:
    """Animate one approved frame with the story's clip engine (bounded takes + QC), Ken Burns on failure."""
    from job_queue import JobCancelled
    from services import router, studio_video

    aid, i, chunk = story["_id"], seg["index"], seg["chunk"]
    engine = clip_engine(story)
    if i in (story.get("media") or {}).get("paid_scene_indices", []):
        engine = "studio"
    if engine == "cloud" and story.get("autopilot"):
        from services import cloud_budget, cloud_video
        est = cloud_video.seconds_for(story.get("clip_cloud_model") or "", seg["dur"]) * \
            cloud_video.MODELS[cloud_video.model_id(story.get("clip_cloud_model") or "")]["usd_per_s"]
        if not await cloud_budget.available(est):
            engine = "studio"  # today's fal budget/credit is used up: the local GPU animates the rest
    raw = MEDIA_ROOT / "tmp" / f"{aid}-raw-{i:02d}.mp4"
    entry = {"index": i, "engine": engine, "takes": 0, "status": "fallback", "qc": {}, "reason": "", "job_id": job_id}
    entry.update(motion_transfer=bool(motion_reference(story, chunk)), lipsync_requested=bool(chunk.get("lipsync")))
    errors = []
    if i in ((story.get("media") or {}).get("reuse_raw") or []) and raw.exists():
        # language version: the source story's approved animation, re-voiced and re-captioned
        await media.compose_ai_clip(raw, seg["aud"], seg["cap"], seg["clip"], seg["dur"],
                                    hook_card=seg.get("hook_card"), voice_volume=seg["voice_volume"], fit="hold",
                                    caption_pos=(ctx or {}).get("opts", {}).get("caption_pos", "bottom"),
                                    silence_pad=seg.get("silence_pad", 0.0))
        entry.update(status="animated", engine="reused", takes=0)
        await _record_clip(aid, entry)
        return entry
    if note:
        await note(f"Scene {i + 1}: reading the approved frame to plan its motion")
    no_reveal = engine == "studio" and studio_video.clip_model() == "wan22_a14b"
    # director re-take: the owner's motion direction replaces the planned motion; a new retake number gives new seeds
    # and a new studio fingerprint (take + 10*retake) instead of returning the cached take
    direction, retake = str(seg.get("direction") or "").strip()[:600], int(seg.get("retake") or 0)
    lines = narration_parts(chunk, seg["dur"]) if engine == "studio" and not motion_reference(story, chunk) else [""]
    beats = chunk.get("motion_beats") or []
    if beats and lines and lines != [""]:  # director's visible action for each part (spread the beats over the parts)
        lines = [f"{ln} — visible action: {beats[min(len(beats) - 1, k * len(beats) // len(lines))]}" for k, ln in enumerate(lines)]
    prompt = (motion_prompt({**chunk, "video_prompt": direction}, style, no_reveal=no_reveal, story=story) if direction
              else await grounded_motion_prompt(chunk, seg["frame"], style, no_reveal=no_reveal, story=story,
                                                line=lines[0],
                                                part=f"part 1 of {len(lines)}" if len(lines) > 1 else ""))
    salt = f":r{retake}" if retake else ""
    for take in range(1, MAX_CLIP_TAKES + 1):
        entry["takes"] = take
        try:
            if engine == "studio":
                seed = int(hashlib.sha256(f"{aid}:{i}:{take}{salt}".encode()).hexdigest()[:8], 16)
                driver = motion_reference(story, chunk)
                res = await studio_video.generate_clip(aid, i, seg["frame"], prompt, raw, take=take + 10 * retake, seed=seed,
                                                       driver=driver,
                                                       note=note, job_id=job_id)
                qc = res.get("qc") or {}
                if len(lines) > 1 and not qc.get("hard_fail"):
                    await _extend_motion(story, seg, raw, lines, style, no_reveal, take + 10 * retake, salt, note, job_id, entry)
            elif engine == "cloud":
                from job_queue import is_cancelled
                from services import cloud_video, keys
                key, source = cloud_video.resolve_key({"FAL_KEY": keys.get("FAL_KEY")})
                if not key:
                    raise RuntimeError("cloud clips need a FAL_KEY (Settings → API keys) — platform key not available")

                async def cloud_note(text, _i=i):
                    if note:
                        await note(f"Scene {_i + 1}: {text}")
                seed = int(hashlib.sha256(f"{aid}:{i}:{take}{salt}".encode()).hexdigest()[:8], 16)
                res = await cloud_video.generate(story.get("clip_cloud_model") or "", seg["frame"], prompt, seg["dur"], raw,
                                                 key, seed=seed, note=cloud_note,
                                                 cancelled=(lambda: bool(job_id) and is_cancelled(job_id)))
                entry.update(model=res["model"], key_source=source)
                await _save_cost(aid, "video", res["usd"])
                if story.get("autopilot"):
                    from services import cloud_budget
                    await cloud_budget.spend(res["usd"])
                qc = await studio_video.qc_clip(raw, seg["frame"])
            else:
                if note:
                    await note(f"Scene {i + 1}: Google Veo is animating the approved frame")
                data = await router._veo_video(prompt, seg["dur"], seg["frame"])
                raw.parent.mkdir(parents=True, exist_ok=True)
                raw.write_bytes(data)
                qc = await studio_video.qc_clip(raw, seg["frame"])
            entry["qc"] = qc
            if qc.get("hard_fail"):
                errors.append(f"take {take}: QC " + "; ".join(qc["hard_fail"]))
                continue
            ident = await _clip_identity_check(story, seg["frame"], raw, i)
            entry["identity"] = ident
            if not ident.get("ok", True):
                errors.append(f"take {take}: character QC " + "; ".join(ident["issues"]))
                continue
            video, fit = raw, "hold"
            if chunk.get("lipsync"):
                video, fit = await _lipsync(aid, i, raw, seg, entry, note)
            await media.compose_ai_clip(video, seg["aud"], seg["cap"], seg["clip"], seg["dur"],
                                        hook_card=seg.get("hook_card"), voice_volume=seg["voice_volume"], fit=fit,
                                        caption_pos=(ctx or {}).get("opts", {}).get("caption_pos", "bottom"),
                                        silence_pad=seg.get("silence_pad", 0.0))
            entry.update(status="animated", reason="")
            if engine == "gemini_veo":
                await _save_cost(aid, "video", round(0.05 * seg["dur"], 3))
            break
        except JobCancelled:
            raise
        except Exception as e:
            errors.append(f"take {take}: {str(e)[:220]}")
            if getattr(e, "code", "") in ("NOT_CONFIGURED", "STUDIO_REFUSED_ENV_PROBE") or engine == "gemini_veo" and "key" in str(e).lower():
                break  # configuration problems do not improve on retry
            if engine == "cloud" and ("submit failed 4" in str(e) or "FAL_KEY" in str(e)):
                break  # key / balance / validation errors: a second paid attempt would fail the same way
    if entry["status"] != "animated" and engine == "cloud" and story.get("autopilot") and errors:
        # fal refused or failed: an autopilot scene is never left as a still for that — the local GPU animates it;
        # a credit/auth refusal also switches the rest of the day to the GPU
        from services import cloud_budget
        if cloud_budget.CREDIT_ERROR.search(" ".join(errors)):
            await cloud_budget.exhaust(errors[-1])
        print(f"[clip] scene {i + 1}: fal failed ({errors[-1][:160]}) — local GPU", flush=True)
        return await animate_segment({**story, "clip_engine": "studio"}, seg, style, job_id, note, ctx)
    if entry["status"] != "animated":
        entry["reason"] = " | ".join(errors)[:600] or "no clip produced"
        ident = entry.get("identity") or {}
        if ctx is not None and errors and all("character QC" in e for e in errors) and ident.get("issues"):
            # every take broke the character bible although the still passed: the still itself is suspect, so the
            # scene fails QC (the fallback would show the same still)
            prev = ctx.setdefault("frame_qc", {}).get(str(i)) or {}
            ctx["frame_qc"][str(i)] = {**prev, "ok": False, "clip_issues": ident["issues"][:3],
                                       "issues": (prev.get("issues") or []) + [f"animated frames: {ident['issues'][0]}"]}
        print(f"[pipeline] scene {i + 1} clip fell back to a still: {entry['reason']}", flush=True)
        if ctx:
            entry["fallback"] = await _render_still(ctx, i, chunk, seg["frame"], seg["aud"], seg["cap"], seg["clip"],
                                                    seg["dur"], hook_card=seg.get("hook_card"),
                                                    silence_pad=seg.get("silence_pad", 0.0),
                                                    rate_mult=seg.get("rate_mult", 1.0))
        else:
            await media.make_segment_clip(seg["frame"], seg["aud"], seg["cap"], seg["clip"], shots.kenburns(chunk.get("camera")),
                                          seg["dur"], rate_mult=seg.get("rate_mult", 1.0), hook_card=seg.get("hook_card"),
                                          silence_pad=seg.get("silence_pad", 0.0), voice_volume=seg["voice_volume"])
    await _record_clip(aid, entry)
    return entry


async def _lipsync(aid, i, raw: Path, seg: dict, entry: dict, note=None):
    """Talking character (roadmap #9): the animated take re-rendered with the mouth following the narration. The
    narration is padded with the scene's leading silence first, so mouth and voice share one timeline. Any failure
    (no human face, tool missing) keeps the plain take. Returns (video, compose fit)."""
    from services import lipsync
    if not lipsync.available():
        entry["lipsync"] = "not installed"
        return raw, "hold"
    pad = float(seg.get("silence_pad") or 0.0)
    drive = MEDIA_ROOT / "tmp" / f"{aid}-lipaudio-{i:02d}.wav"
    await media.run_ffmpeg("ffmpeg", "-y", "-i", str(seg["aud"]), "-af",
                           (f"adelay={int(pad * 1000)}:all=1," if pad > 0 else "") + "aresample=16000", "-ac", "1", str(drive))
    try:
        synced = await lipsync.apply(aid, i, raw, drive, note=note)
    except Exception as e:
        entry["lipsync"] = f"skipped: {str(e)[:160]}"
        print(f"[pipeline] scene {i + 1} lip-sync skipped: {str(e)[:200]}", flush=True)
        return raw, "hold"
    finally:
        drive.unlink(missing_ok=True)
    out = MEDIA_ROOT / "tmp" / f"{aid}-lip-{i:02d}.mp4"
    shutil.copyfile(synced, out)
    entry["lipsync"] = "done"
    return out, "sync"


async def _render_clips(ctx, setp, job_id):
    """Second pass in clip mode: animate the planned scenes one by one (single studio GPU)."""
    pending = sorted(ctx.get("deferred", []), key=lambda d: d["index"])
    if not pending:
        return
    aid = ctx["story_id"]
    n = len(pending)
    for k, seg in enumerate(pending):
        pct = 30 + int(k / n * 30)

        async def note(text, _pct=pct):
            await setp(_pct, text)
            await set_story_async(aid, stage=f"Clips {k + 1}/{n} · {text}")

        await animate_segment(ctx["story"], seg, ctx["style"], job_id=job_id, note=note, ctx=ctx)
    await setp(60, f"{n} scene clip(s) done")


async def _assemble_video(ctx, setp):
    """Concat segments → mix music + ambience → append end card. Returns (main, mixed, final)."""
    aid = ctx["story_id"]
    channel = ctx["channel"]
    story = ctx["story"]

    await setp(62, "Stitching")
    await set_story_async(aid, stage="Stitching")
    clips = _included_clips(aid, (story.get("script") or {}).get("chunks") or [])
    main = MEDIA_ROOT / "final" / f"{aid}_main.mp4"
    await media.concat_clips(clips, main, transition=_transition(ctx["opts"]), grade=_grade(ctx["opts"]))

    mixed = MEDIA_ROOT / "final" / f"{aid}_mix.mp4"
    await _music_mix(story, channel, ctx["opts"], main, mixed)

    end_clip = await _end_card(channel, aid)
    final = MEDIA_ROOT / "final" / f"{aid}.mp4"
    ending = await _ending_clips(story, channel, ctx["opts"], aid)
    await media.concat_clips([mixed] + ending + [end_clip], final)
    await _watermark(final, channel)
    return main, mixed, final


async def _watermark(final: Path, channel: dict):
    """The channel's logo on every finished video (channel.watermark = {path, position, width_frac, opacity}; owner
    2026-10-26: GD_Shrimad_Katha's Gokuldham logo, top-right, against re-posting). A missing logo never fails a render."""
    wm = (channel or {}).get("watermark") or {}
    logo = Path(wm.get("path") or "")
    if not wm.get("enabled", True) or not logo.is_file():
        return
    try:
        await media.watermark(Path(final), logo, width_frac=float(wm.get("width_frac", 0.09)),
                              opacity=float(wm.get("opacity", 0.65)), position=wm.get("position", "top_right"))
    except Exception as e:
        print(f"[pipeline] watermark failed for {final}: {str(e)[:200]}", flush=True)


def compact_credits(music: str, sfx: list, stock_credit: str = "") -> str:
    """One licence-compliant credit line from the CC BY music / sound / stock attributions ('' when none needed)."""
    parts = []
    m = re.search(r'"([^"]+)" by ([^(,]+?)\s*(\(([^)]+)\))?,', music or "")
    if m:
        parts.append(f'music "{m.group(1)}" by {m.group(2).strip()}' + (f" ({m.group(4)})" if m.group(4) else ""))
    elif music:
        parts.append(music.rstrip("."))
    authors = []
    for s_ in sfx or []:
        a = re.search(r" by (.+?), CC BY", s_)
        if a and a.group(1).strip() not in authors:
            authors.append(a.group(1).strip())
    if authors:
        parts.append("sound effects by " + ", ".join(authors[:-1]) + (" & " if len(authors) > 1 else "") + authors[-1]
                     + " via Wikimedia Commons")
    if stock_credit:
        parts.append(stock_credit.rstrip("."))
    return ("Credits (CC BY): " + "; ".join(parts) + ".") if parts else ""


async def _ending_clips(story, channel, opts, aid) -> list:
    """Clips between the story and the end card: a teaser Short's spoken "full story on the channel" card, then the
    owner's tagline. The final gate skips this designed ending (media.outro_sec)."""
    out = []
    if story.get("teaser_of"):
        from services import router, shorts
        key = hashlib.sha256(f"{shorts.TEASER_CTA}|{opts.get('voice_spec')}|{media.canvas()}".encode()).hexdigest()[:10]
        cta = MEDIA_ROOT / "tmp" / f"{aid}-cta-{key}.mp4"
        try:
            if not cta.exists():
                audio = MEDIA_ROOT / "tmp" / f"{aid}-cta-{key}.wav"
                await router.tts(shorts.TEASER_CTA, opts["voice_spec"], opts["lang"], audio,
                                 direction="suspense emotion, medium pace", expressive=True)
                png = MEDIA_ROOT / "tmp" / f"{aid}-cta-{key}.png"
                await asyncio.to_thread(media.render_tagline_card, shorts.TEASER_CTA + " ▶", png)
                await media.make_voiced_card_clip(png, audio, cta)
            out.append(cta)
        except Exception as e:
            print(f"[pipeline] teaser CTA card failed for {aid}: {str(e)[:200]}", flush=True)
    tag = await _tagline_clip(story, channel, opts, aid)
    if tag:
        out.append(tag)
    if out:
        await db.stories.update_one({"_id": aid}, {"$set": {
            "media.outro_sec": round(sum(media.ffprobe_duration(c) for c in out) + 3.2, 1)}})
    return out


async def _end_card(channel, aid) -> Path:
    """The channel end card, cached by channel name + CTA + frame size — a reused card kept the old channel name after
    the rename to GD_Shrimad_Katha (Garuda re-compile, 2026-10-25)."""
    name = channel.get("name", "StoryForge")
    cta = channel.get("cta_text", "Subscribe for more stories")
    key = hashlib.sha256(f"{name}|{cta}|{media.canvas()}".encode()).hexdigest()[:10]
    end_clip = MEDIA_ROOT / "tmp" / f"{aid}-end-{key}.mp4"
    if not end_clip.exists():
        end_png = MEDIA_ROOT / "tmp" / f"{aid}-end-{key}.png"
        await asyncio.to_thread(media.render_endcard, name, cta, end_png)
        await media.make_endcard_clip(end_png, end_clip)
    return end_clip


DEFAULT_TAGLINE = "भगवत्प्राप्ति की ओर बढ़ते रहिए, भगवान की दिव्य कथाओं, गुणगान और कीर्तन से जुड़े रहिए। राधे राधे! 🙏🌸"


async def _tagline_clip(story, channel, opts, aid) -> Path | None:
    """Every video ends with the owner's tagline (2026-10-25), spoken by the video's narrator over a devotional card,
    before the end card. Channel field "tagline" overrides VIDEO_TAGLINE; "-" turns it off."""
    import re as _re
    from services import router
    text = str(channel.get("tagline") or os.environ.get("VIDEO_TAGLINE") or DEFAULT_TAGLINE).strip()
    if not text or text == "-":
        return None
    spoken = _re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text).strip()
    # the card also shows where the katha is from (owner 2026-12-04: "mention skandha and adhyay"), not spoken
    from services import book_source
    source = book_source.viewer_label(story.get("source_ref") if isinstance(story.get("source_ref"), dict) else {})
    key = hashlib.sha256(f"{text}|{source}|{opts.get('voice_spec')}|{media.canvas()}".encode()).hexdigest()[:10]
    clip = MEDIA_ROOT / "tmp" / f"{aid}-tagline-{key}.mp4"
    if clip.exists():
        await db.stories.update_one({"_id": aid}, {"$set": {"media.outro_sec": round(media.ffprobe_duration(clip) + 3.2, 1),
                                                            "media.tagline": True}})
        return clip
    try:
        audio = MEDIA_ROOT / "tmp" / f"{aid}-tagline-{key}.wav"
        await router.tts(spoken, opts["voice_spec"], opts["lang"], audio,
                         direction="devotional emotion, slow pace", expressive=True,
                         speed=min(1.0, float(channel.get("voice_speed", 1.0))))
        png = MEDIA_ROOT / "tmp" / f"{aid}-tagline-{key}.png"
        await asyncio.to_thread(media.render_tagline_card, text, png, source)
        await media.make_voiced_card_clip(png, audio, clip)
        # the final gate skips the designed ending (tagline + end card) when looking for frozen pictures / silence
        await db.stories.update_one({"_id": aid}, {"$set": {"media.outro_sec": round(media.ffprobe_duration(clip) + 3.2, 1),
                                                            "media.tagline": True}})
        return clip
    except Exception as e:  # a missing tagline must not lose the video; it is reported
        print(f"[pipeline] tagline clip failed for {aid}: {str(e)[:200]}", flush=True)
        return None


SCENE_DISSOLVE = float(os.environ.get("SCENE_DISSOLVE_S", "0.25"))


def _grade(opts: dict) -> str:
    return media.FINISH_GRADE if (opts or {}).get("finish", "cinematic") == "cinematic" else ""


def _transition(opts: dict) -> float:
    return SCENE_DISSOLVE if (opts or {}).get("transition", "dissolve") == "dissolve" else 0.0


async def _sfx_layer(story, opts, main: Path) -> Path:
    """Scene-timed sound effects under the narration (services/sfx). Returns the file to put music under."""
    from services import sfx
    if opts.get("sfx", "auto") == "off":
        report = []
    else:
        out = MEDIA_ROOT / "final" / f"{story['_id']}_sfx.mp4"
        try:
            report = await sfx.mix_into(story, main, out, overlap=_transition(opts))
        except Exception as e:
            print(f"[pipeline] SFX layer skipped: {str(e)[:200]}", flush=True)
            report = []
        if report:
            main = out
    await db.stories.update_one({"_id": story["_id"]}, {"$set": {"media.sfx": sfx.summary(report)}})
    return main


async def _music_mix(story, channel, opts, main: Path, mixed: Path):
    from services import music

    chunks = (story.get("script") or {}).get("chunks") or [{}]
    mood = chunks[0].get("music_mood") or channel.get("music_mood") or "devotional"
    bed_in = await _sfx_layer(story, opts, main)
    info = await music.mix(story["_id"], mood, opts.get("music", "auto"), bed_in, mixed, channel.get("music_volume", 0.16))
    if bed_in != main:
        bed_in.unlink(missing_ok=True)
    await db.stories.update_one({"_id": story["_id"]}, {"$set": {"media.music": info}})
    story.setdefault("media", {})["music"] = info
    return info


async def _qa_pass(story, channel):
    try:
        qa_, c_ = await agents.run_qa(story, channel)
        await _save_cost(story["_id"], "llm", c_)
        return qa_
    except Exception as e:
        print(f"[pipeline] QA unavailable: {str(e)[:120]}", flush=True)
        return {"passed": None, "score": None, "checks": [], "issues": [],
                "note": "QA agent temporarily unavailable (API quota) — rerun after quota resets"}


async def _metadata_pass(story, channel):
    try:
        m_, c_ = await agents.make_metadata(story, channel)
        await _save_cost(story["_id"], "llm", c_)
        return m_
    except Exception as e:
        print(f"[pipeline] metadata unavailable: {str(e)[:120]}", flush=True)
        return {"title": story.get("title_english") or story.get("title_hindi", ""),
                "description": story.get("moral", ""),
                "hashtags": ["stories", "india", "mythology", "shorts"],
                "thumbnail_text": story.get("title_english", "")[:40],
                "note": "auto-metadata unavailable (API quota) — rerun later"}


THUMB_EMOTIONS = {"fear", "anger", "rage", "shock", "surprise", "terror", "grief", "sorrow", "awe", "tension", "arrogance",
                  "determination", "mystery", "fury", "despair", "horror", "defiance", "devotion", "suspense"}


def thumb_scene(story: dict) -> int:
    """Scene whose still makes the best thumbnail: a close shot of the main character at a strong emotion on a key
    beat, among stills that passed character QC. Wide / crowd shots read as noise at thumbnail size."""
    chunks = (story.get("script") or {}).get("chunks") or []
    qc = (story.get("media") or {}).get("frame_qc") or {}
    main = ((story.get("characters") or [{}])[0] or {}).get("id")
    frames = MEDIA_ROOT / "frames" / str(story.get("_id"))
    best, best_score = 0, None
    for i, c in enumerate(chunks):
        if c.get("excluded") or (qc.get(str(i)) or {}).get("ok") is False or not (frames / f"{i:02d}.png").exists():
            continue
        shot = str(c.get("image_prompt") or c.get("visual") or "").lower()[:40]
        score = (3 if "close-up" in shot or "close up" in shot else 1 if "medium" in shot else -2 if "wide" in shot else 0)
        score += 2 if str(c.get("emotion") or "").lower() in THUMB_EMOTIONS else 0
        score += 2 if str(c.get("beat") or "").lower() in ("climax", "twist", "hook") else 0
        score += 1 if main and main in (c.get("cast") or []) else 0
        score -= 2 if c.get("crowd") else 0
        score -= 1 if len(c.get("cast") or []) > 2 else 0
        if best_score is None or score > best_score:
            best, best_score = i, score
    return best


async def _thumbnail(story, channel, ctx, meta, char_path):
    from services import router

    aid = ctx["story_id"]
    main_char = (story.get("characters") or [{}])[0]
    # the most striking still of the video as thumbnail art — zero extra image calls (owner 2026-11-21: a stiff
    # standing figure from scene 1 got no clicks; the Krishna video's close-up face did)
    fresh = await _load_story(aid) or story  # this render's character-QC results
    thumb_art = MEDIA_ROOT / "frames" / aid / f"{thumb_scene({**story, 'media': fresh.get('media') or {}}):02d}.png"
    if not thumb_art.exists():
        thumb_art = MEDIA_ROOT / "frames" / aid / "00.png"
    if not thumb_art.exists():
        thumb_art = MEDIA_ROOT / "tmp" / f"{aid}-thumb-raw.png"
        result = await router.image(
            f"Dramatic viral YouTube Shorts thumbnail artwork, vertical 9:16, extreme emotional close-up, "
            f"high contrast rim lighting, {ctx['style']}. Main character: {main_char.get('description', ctx['anchor'][:300])}. "
            f"Full continuity lock: {ctx['anchor']}. Scene: {story.get('climax', '')}. No text, no watermark.",
            thumb_art, ref_image=char_path, session=f"thumb-{aid}",
            require_reference=True, quality_required=True)
        if result.get("provider") not in ("procedural", "pexels"):
            await _save_cost(aid, "image", media.IMAGE_PRICE)
    thumb_path = MEDIA_ROOT / "thumbs" / f"{aid}.jpg"
    await asyncio.to_thread(
        media.overlay_title_on_image, thumb_art,
        meta.get("thumbnail_text") or story.get("title_english") or story.get("title_hindi", ""),
        channel.get("name", ""), thumb_path)


async def produce_video(story_id: str, setp, job_id=""):
    import shutil
    from job_queue import is_cancelled, JobCancelled
    from services.ocr import disk_guard

    disk_guard()
    story = await _load_story(story_id)
    channel = await _load_channel(story)
    from services import licensing
    licensing.set_for(channel)  # attribution-free channel: no credited music / sounds
    mode = story.get("mode") or (channel.get("mode") or "slide")
    if mode == "stitch":
        return await produce_stitch(story_id, setp, job_id)

    async def set_story(**kw):
        await set_story_async(story_id, **kw)

    chunks = render_chunks(story)
    if not chunks:
        raise RuntimeError("story has no script — generate the script first")

    consistency_sheet = story.get("character_sheet") or {}
    if consistency_sheet.get("visuals_stale"):
        (MEDIA_ROOT / "char" / f"{story_id}.png").unlink(missing_ok=True)
        for sub in ("frames", "clips"):
            shutil.rmtree(MEDIA_ROOT / sub / story_id, ignore_errors=True)

    opts = render_opts.resolve(story, channel)
    media.set_canvas(opts["aspect"])
    render_state = _invalidate_for_settings(story_id, story, opts)

    await set_story(status="rendering", stage="Fact check & edit")
    if (story.get("script") or {}).get("imported_verbatim"):
        editor = (story.get("script") or {}).get("editor") or {}
        await setp(2, "Using supplied dialogue and visuals verbatim")
        await set_story(stage="Supplied script locked")
        if ((story.get("script") or {}).get("flow") or {}).get("version") != agents.FLOW_EVENTS_VERSION \
                and not (story.get("script") or {}).get("history"):  # history: checked against its facts sheet instead
            # a supplied/locked script is never rewritten, but its storyline result and virality must come from the
            # current checker: Yayati carried a v1 result (a moral counted as an event, capped 55) that would have
            # blocked the finished video at the final gate (2026-10-26)
            await _story_gate(story_id, story, set_story, setp, fix=False)
    elif _prepared(story):
        editor = story["script"]["editor"]
        await setp(2, "Script prepared ahead of the render (fact check, storyline, virality) — drawing")
    elif _script_voiced(story):
        # a retry of a render that already passed the fact check and recorded its narration (owner 2026-11-07: "GPU
        # never idle"): re-running 2-3 h of CPU editing on narration that is already spoken kept the GPU idle — Chand
        # Sadagar re-entered the editor pass on retry because its visuals/cast changed after approval (consistency
        # fixes) and its virality (62) is under the 85 tuning target
        editor = story["script"]["editor"]
        await setp(2, "Fact check passed earlier and the narration is recorded — continuing the render")
    elif _editor_approved(story):
        # the script already passed fact-check and the virality target and has not changed since: a restart or a
        # repair must not re-run 15-30 minutes of LLM editing (owner 2026-10-22: correct only what is defective)
        editor = story["script"]["editor"]
        await setp(2, "Fact check already passed for this script")
    else:
        await setp(2, "Fact check & editor pass")
        chunks, editor = await _editor_pass(story_id, story, channel, set_story)
        if editor.get("factual_ok") is False:  # enforce: a second correction pass on the corrected script
            await setp(3, "Fact check found errors — second correction pass")
            chunks, editor = await _editor_pass(story_id, story, channel, set_story)
            story["script"].setdefault("editor", {})["second_pass"] = True
            print(f"[pipeline] fact-check second pass for {story_id}: factual_ok={editor.get('factual_ok')}", flush=True)
            _fact_gate(story, editor)
        await _story_gate(story_id, story, set_story, setp)
        await _viral_tune(story_id, story, channel, set_story, setp)
        if story["script"].get("editor", {}).get("factual_ok") is not False:
            story["script"]["editor"]["approved_hash"] = _script_hash(story)
            await set_story(script=story["script"])
    chunks = render_chunks(story)
    chunks = await _native_narration(story_id, story, channel, chunks, setp)

    # cast must match what each shot's text shows, before any still is drawn (covers scripts written earlier); a
    # render that already has stills keeps the casts they were drawn and checked against
    has_stills = any((MEDIA_ROOT / "frames" / story_id).glob("[0-9][0-9].png"))
    if not has_stills and not (story.get("script") or {}).get("history"):
        # a shot cut mid-sentence by the old multi-shot splitter is joined back before anything is drawn or voiced:
        # the final gate blocked such videos for "unfinished sentences" after the whole render (2026-11-11)
        from services import multishot
        n = multishot.rejoin_fragments(story["script"]["chunks"])
        if n:
            chunks = render_chunks(story)
            await set_story(script=story["script"])
            print(f"[pipeline] {story_id}: {n} mid-sentence shot cut(s) joined back before drawing", flush=True)
    from services import production_images
    paid_production = (not has_stills and mode in {"clip", "slide"} and not story.get("source_story_id")
                       and production_images.enabled())
    fixed = [] if has_stills else scene_direction.reconcile_cast(story, chunks)
    if fixed:
        print(f"[pipeline] cast reconciled with the shot text for {story_id}: shots {fixed}", flush=True)
        story["script"]["chunks"][:len(chunks)] = chunks
        await set_story(script=story["script"])

    # one frozen moment per still, fitting its framing (calibration 2026-10-23: 47 % of first-pass stills were
    # collages / duplicates / extra people because clip-style shot text was drawn all at once) — services/frame_text.py
    # history scripts are written as one frozen moment per painting already (services/history_script) — the local
    # rewrite would cost hours of CPU and could change checked text (Ages of India pilot, 2026-11-22)
    if not has_stills and os.environ.get("FRAME_TEXT", "1") == "1" and not (story.get("script") or {}).get("history"):
        from services import frame_text
        await setp(None, "Writing one still-image moment per scene")
        done = await frame_text.apply(story, chunks)
        if done:
            print(f"[pipeline] frame text for {story_id}: {len(done)} scene(s)", flush=True)
            story["script"]["chunks"][:len(chunks)] = chunks
            await set_story(script=story["script"])

    # ── Pre-flight: guarantee chunks have cast keys and the roster exists ─
    # Parser-produced scripts arrive with cast-less chunks and a prose bible.
    # Build_request rejects missing cast keys; studio_local needs a structured
    # roster. Produce both here so the character-sheet stage is reached with
    # valid data.
    for _ch in (story["script"].get("chunks") or []):
        if isinstance(_ch, dict) and "cast" not in _ch:
            _ch["cast"] = []
        elif isinstance(_ch, dict) and isinstance(_ch.get("cast"), list) and len(set(_ch["cast"])) < len(_ch["cast"]):
            # one id twice in a scene's cast (Virasena scene 3, 2026-11-12) is mechanical: dropped, never a hold
            _ch["cast"] = list(dict.fromkeys(_ch["cast"]))
    await db.stories.update_one(
        {"_id": story_id},
        {"$set": {"script.chunks": story["script"]["chunks"]}})

    # two-way asset library: take what the library has (establishing plates), queue what it lacks
    if not (story.get("script") or {}).get("imported_verbatim"):
        # a script whose names and cast contradict each other is never drawn (2026-10-26, Hemu: three characters
        # named "Hemu", the prince called "Veer" in 17 visuals) — checked before any portrait costs GPU time
        from services import script_consistency
        stop = [x for x in script_consistency.check(story, chunks, fix=False) if x.get("blocking")]
        if stop:
            await db.stories.update_one({"_id": story_id}, {"$set": {"media.consistency": stop}})
            raise StoryRejected("script consistency: " + "; ".join(x["detail"] for x in stop)[:300])

    if mode != "stock" and not story.get("source_story_id"):
        from services import script_consistency as _sc
        adopted = await _sc.adopt_library(story, story["script"]["chunks"])  # named in a scene, known to the library
        if adopted:
            print(f"[pipeline] {story_id}: library characters adopted into the cast: {adopted}", flush=True)
        from services import asset_needs
        await setp(4, "Asset library: matching locations and elements")
        await asset_needs.prepare(story, story["script"]["chunks"])
        # every character built distinctly BEFORE any scene (owner review 2026-10-22)
        from services import cast_builder, cast_design, preflight

        async def _cast_note(text):
            await setp(5, text)
            await set_story(stage=text)

        async def _build_cast():
            try:
                # cast frozen once stills exist: a look-alike re-render mid-render changed a reference portrait, the
                # stills request changed with it and the whole 24-scene batch was redrawn (Vishwamitra ×3, 2026-10-27)
                built = await cast_builder.build(story, note=_cast_note, look_alikes=not has_stills)
            except Exception as e:  # recorded, never swallowed: the preflight below holds the story on it
                built = {"build_error": str(e)[:300]}
                print(f"[pipeline] cast build failed for {story_id}: {str(e)[:200]}", flush=True)
            cast_design.apply_states(story, chunks)  # the older selves, also in this render's own scene list
            print(f"[pipeline] cast built for {story_id}: {built}", flush=True)
            return built

        paid_portraits = {}
        if paid_production:
            await _cast_note("Checking reference portraits before scene production")
            paid_portraits = await production_images.portraits(story, chunks, render_opts.art_style(story, channel), _cast_note)
        built = await _build_cast()
        # render contract before any scene is drawn (owner 2026-10-28): a part of the cast that failed, a stage that was
        # never drawn, a cast id the stills request cannot resolve, a woman's portrait with a beard → ONE repair (the
        # rejected portraits dropped, the cast rebuilt), else the story is held with the reasons
        from services import portrait_qc
        await set_story(stage="Preflight: checking the cast before any scene is drawn")
        problems = preflight.check(story, chunks, channel, report=built) + \
            await portrait_qc.problems(story, chunks, drop=not has_stills)
        if problems and not has_stills:
            print(f"[pipeline] preflight {story_id}: {problems} — rebuilding the cast once", flush=True)
            await set_story(stage="Preflight: repairing the cast before any scene is drawn")
            built = await _build_cast()
            problems = preflight.check(story, chunks, channel, report=built) + await portrait_qc.problems(story, chunks)
        if problems:
            raise StoryHeld(problems)
        if paid_portraits:
            await production_images.save_verified_portraits(story, paid_portraits)
        # script ↔ visual consistency on the text, before anything is drawn (owner 2026-10-26): contradictory hair
        # colours in a scene's visual are corrected for the age the character has there; the rest is reported
        from services import script_consistency
        issues = script_consistency.check(story, chunks, fix=True)
        if issues:
            await db.stories.update_one({"_id": story_id}, {"$set": {"media.consistency": issues,
                                                                     "script.chunks": story["script"]["chunks"]}})
            print(f"[pipeline] consistency {story_id}: {[(x['scene'], x['kind'], x['detail'][:80]) for x in issues]}",
                  flush=True)

    if story.get("characters"):
        need_fix = any(isinstance(ch, dict) and not ch.get("cast")
                       for ch in (story["script"].get("chunks") or []))
        if need_fix:
            try:
                from tasks import _fix_cast_metadata
                changed = await _fix_cast_metadata(
                    story["script"], story["characters"])
                if changed:
                    await db.stories.update_one(
                        {"_id": story_id},
                        {"$set": {"script.chunks": story["script"]["chunks"]}})
            except Exception as e:
                print(f"[pipeline] cast fill failed ({str(e)[:140]})",
                      flush=True)
    else:
        empties = sum(1 for ch in (story["script"].get("chunks") or [])
                      if isinstance(ch, dict) and not ch.get("cast"))
        total = len(story["script"].get("chunks") or [])
        print(f"[pipeline] WARNING: no characters — {empties}/{total} scenes "
              f"will render environment-only", flush=True)

    await set_story(status="rendering", stage="Character sheet", error="")
    await setp(5, "Character sheet")
    cs = story.get("character_sheet") or {}
    anchor = cs.get("anchor") or "; ".join(
        f"{c.get('name')}: {c.get('description')}" for c in story.get("characters", []))
    style = render_opts.art_style(story, channel)
    # stock mode uses real footage, so there is no character sheet to keep generated stills consistent with
    if paid_production:
        await _cast_note("Generating difficult scene stills with Gemini")
        await production_images.scenes(story, chunks, style, opts["aspect"], MEDIA_ROOT, _cast_note)
    char_path = None if mode == "stock" else await _character_sheet(story_id, story, mode, anchor, style)

    plan = clip_plan(story, chunks)
    _, max_seconds = story_limits(story)
    ctx = {"story_id": story_id, "story": story, "channel": channel, "chunks": chunks,
           "mode": mode, "style": style, "anchor": anchor, "char_path": char_path, "opts": opts,
           "editor": editor, "clip_plan": set(plan), "deferred": [], "seg_span": 22 if plan else 50,
           "narrator": await _narrator(story), "cast": await _voice_cast(story, channel),
           "stock_picks": dict((story.get("media") or {}).get("stock") or {}), "stock_used": set(), "frame_qc": {},
           "seg_budget": max(4.0, (max(30, min(max_seconds, int(story.get("target_seconds") or 90))) - 3.2)
                             / max(len(chunks), 1))}
    if mode == "stock":
        from services import stock
        if not any(stock.configured().values()):
            raise RuntimeError("Stock footage needs PEXELS_API_KEY or PIXABAY_API_KEY on the server")
        await set_story(stage="Finding stock footage")
        await setp(6, "Choosing stock footage searches")
        ctx["stock_used"] = {p.get("id") for p in ctx["stock_picks"].values() if p.get("id")}
        ctx["stock_queries"] = dict(enumerate(await stock.scene_queries(chunks)))
    if job_id and is_cancelled(job_id):
        raise JobCancelled()
    if mode == "storyboard":
        ctx["slides"] = await _storyboard_poster(story_id, chunks, style, anchor, char_path, channel, set_story, setp, job_id)

    if plan:
        await db.stories.update_one({"_id": story_id}, {"$set": {"media.clip_plan": plan}})
    if ctx.get("cast"):
        from services import voice_cast
        await voice_cast.prepare(ctx, setp)
    audio_urls, frame_urls = await _render_all_segments(ctx, setp, job_id)
    await _render_clips(ctx, setp, job_id)
    if (story.get("script") or {}).get("history"):  # name cards, place/date stamps, photo credits, title card
        from services import history_render
        await history_render.overlays(ctx)
    main, mixed, final = await _assemble_video(ctx, setp)

    await setp(72, "QA & metadata")
    await set_story(stage="QA & metadata")
    qa, meta = await asyncio.gather(_qa_pass(story, channel), _metadata_pass(story, channel))
    if (story.get("script") or {}).get("history") and isinstance(meta, dict):
        try:  # Ages of India: chapters, the books used, photo credits (services/history_meta)
            from services import history_meta
            meta["description"] = await history_meta.description(await _load_story(story_id), meta)
        except Exception as e:
            print(f"[pipeline] history description kept plain: {str(e)[:160]}", flush=True)

    picked = (story.get("metadata") or {}).get("thumbnail_text")
    if isinstance(meta, dict) and picked and (story.get("variants") or {}).get("applied_thumbnail") is not None:
        meta["thumbnail_text"] = picked  # the user chose this text from the variants panel
    await setp(86, "Thumbnail")
    await set_story(stage="Thumbnail")
    await _thumbnail(story, channel, ctx, meta if isinstance(meta, dict) else {}, char_path)
    stock_credit = ""
    if mode == "stock":
        from services import stock
        stock_credit = stock.attribution(ctx["stock_picks"])
    music_credit = ((story.get("media") or {}).get("music") or {}).get("attribution", "")
    sfx_credits = ((await db.stories.find_one({"_id": story["_id"]}, {"media.sfx": 1}) or {}).get("media") or {}).get("sfx") or {}
    line = compact_credits(music_credit, sfx_credits.get("credits") or [], stock_credit)
    if isinstance(meta, dict) and line and line not in (meta.get("description") or ""):
        # licence-required credits as ONE line (owner 2026-10-25: the long per-sound block cluttered the description);
        # an attribution-free channel uses no credited material, so this stays empty
        meta["description"] = ((meta.get("description") or "") + "\n\n" + line).strip()

    audio_urls.sort(key=lambda t: t[0])
    frame_urls.sort(key=lambda t: t[0])
    for inter in (main, mixed):  # intermediates — final + segments can rebuild them
        Path(inter).unlink(missing_ok=True)
    # QA hard-fail gate: don't let a script with multiple failing checks sit in
    # the queue looking approvable. The video still renders (we are past the
    # point of no return), but the status tells the human what to expect.
    qa_fail_count = 0
    if isinstance(qa, dict):
        for check in (qa.get("checks") or []):
            if isinstance(check, dict) and check.get("passed") is False:
                qa_fail_count += 1
    qa_score = qa.get("score") if isinstance(qa, dict) else None
    hard_fail = (qa_fail_count >= 3) or (
        isinstance(qa_score, (int, float)) and qa_score < 5)
    qc_failed = sorted(int(k) + 1 for k, v in ctx["frame_qc"].items() if not v.get("ok", True))
    final_status = "needs_rework" if hard_fail or qc_failed else "in_review"
    final_stage = (
        f"Character QC failed on scene {', '.join(map(str, qc_failed))} after regeneration — fix before approving"
        if qc_failed else
        f"QA flagged {qa_fail_count} failing checks (score {qa_score}) — "
        f"review before approving"
        if hard_fail else "Awaiting review"
    )
    if hard_fail:
        print(f"[pipeline] QA hard-fail: {qa_fail_count} checks failed, "
              f"score {qa_score} — marking needs_rework", flush=True)

    # dotted keys: clip_report / clip_plan written during the render must survive
    await set_story(**{
        "status": "needs_rework" if hard_fail else "rendering", "stage": "Verifying final video",
        "media.final_stale": False, "media.content_block": hard_fail,
        "media.paid_repair_id": f"{story_id}/{utcnow().isoformat()}",
        "character_sheet": {**(story.get("character_sheet") or {}), "visuals_stale": False},
        "qa": qa if isinstance(qa, dict) else {},
        "metadata": meta if isinstance(meta, dict) else {},
        "render_state": render_state,
        "media.final": f"/api/media/final/{story_id}.mp4?v={int(time.time())}",   # a rebuilt video gets a new URL
        "media.duration_sec": round(media.ffprobe_duration(final), 1),
        "media.char_sheet": f"/api/media/char/{story_id}.png" if char_path else "",
        "media.audio": [u for _, u in audio_urls],
        "media.frames": [u for _, u in frame_urls],
        "media.thumbnail": f"/api/media/thumbs/{story_id}.jpg",
        "media.aspect": opts["aspect"],
        "media.stock": ctx["stock_picks"] if mode == "stock" else {},
        "media.frame_qc": ctx["frame_qc"],
    })
    if mode != "stock":  # everything this video created goes back into the asset library
        try:
            from services import asset_needs
            await asset_needs.harvest(story_id)
        except Exception as e:
            print(f"[pipeline] asset harvest skipped: {str(e)[:160]}", flush=True)
    await quality_gate(story_id, content_block=hard_fail)


async def _segment_ctx(story, channel, chunks) -> dict:
    """The render context produce_video builds, for re-rendering a single segment."""
    opts = render_opts.resolve(story, channel)
    media.set_canvas(opts["aspect"])
    char_path = MEDIA_ROOT / "char" / f"{story['_id']}.png"
    picks = dict((story.get("media") or {}).get("stock") or {})
    return {"story_id": story["_id"], "story": story, "channel": channel, "chunks": chunks, "opts": opts,
            "mode": story.get("mode") or "slide", "editor": {}, "clip_plan": set(clip_plan(story, chunks)),
            "narrator": await _narrator(story), "cast": await _voice_cast(story, channel),
            "style": render_opts.art_style(story, channel),
            "anchor": (story.get("character_sheet") or {}).get("anchor", ""),
            "char_path": char_path if char_path.exists() else None,
            "stock_picks": picks, "stock_used": {p.get("id") for p in picks.values() if p.get("id")}}


REGEN_KINDS = {"script", "voice", "visual", "all", "motion", "edit"}


async def regenerate_segment(story_id: str, index: int, setp, kind: str = "all", notes: str = "", payload: dict = None,
                             gate: bool = True, fresh: bool = False, assemble: bool = True, recovery_take=None):
    """Re-make one scene. kinds: script | voice | visual | all, and the director's
      motion — keep the approved still, re-animate it (notes = optional motion direction; always a NEW take)
      edit   — image edit of the approved still (payload op: edit | background | relight | inpaint), then character QC and
               re-animation / re-render of that scene only."""
    from services import router
    from services.generation import generation_context
    story = await _load_story(story_id)
    channel = await _load_channel(story)
    from services import licensing
    licensing.set_for(channel)  # attribution-free channel: no credited music / sounds
    chunks = (story.get("script") or {}).get("chunks") or []
    if index < 0 or index >= len(chunks):
        raise RuntimeError("invalid segment index")
    if kind not in REGEN_KINDS:
        raise RuntimeError("invalid regeneration kind")
    chunk = chunks[index]
    aid = story_id
    _voice_volume = float(channel.get("voice_volume") or 1.0)
    had_video = bool((story.get("media") or {}).get("final"))

    if kind == "script":
        await set_story_async(story_id, stage=f"Regenerating script · segment {index + 1}", status="rendering")
        await setp(20, f"Rewriting segment {index + 1}")
        rewritten, cost = await agents.regenerate_chunk(story, channel, index)
        for key in ("voiceover", "visual", "video_prompt"):
            chunk[key] = str(rewritten.get(key) or chunk.get(key) or "")[:2500]
        _invalidate_caches(story_id, {index})
        story["script"]["chunks"] = chunks
        await _save_cost(story_id, "llm", cost)
        await set_story_async(
            story_id, **{"media.final_stale": True, "media.quality": {}}, script=story["script"],
            status="edits_requested" if had_video else "script_ready",
            stage=f"Script updated · segment {index + 1} ready to render")
        return

    await set_story_async(story_id, **{"media.final_stale": True}, stage=f"Regenerating segment {index + 1}", status="rendering")
    await setp(10, f"Segment {index + 1}")
    ctx = await _segment_ctx(story, channel, chunks)
    mode = ctx["mode"]

    audio_dir = MEDIA_ROOT / "audio" / aid
    aud = audio_dir / f"{index:02d}.mp3"
    if kind in {"all", "voice"} or not _audio_ok(aud):
        adur = await _synthesize(ctx, chunk, aud)
        await _save_cost(story_id, "tts", media.tts_cost(chunk.get("voiceover", "")))
    else:
        adur = media.ffprobe_duration(aud)
    dur = max(6.0, min(16.0, adur + 0.6))

    frame = MEDIA_ROOT / "frames" / aid / f"{index:02d}.png"
    char_path = MEDIA_ROOT / "char" / f"{aid}.png"
    if mode == "stock" and (kind in {"all", "visual"} or not frame.exists()):
        from services import stock
        ctx["stock_picks"].pop(str(index), None)  # a different clip than the current one (its id stays in "used")
        ctx["stock_queries"] = dict(enumerate(await stock.scene_queries(chunks)))
        frame.unlink(missing_ok=True)
        if not await _stock_visual(ctx, index, chunk, frame, dur):
            from services import pexels
            if not await pexels.fetch_photo(chunk.get("video_prompt") or chunk.get("visual") or "", frame):
                await _ai_frame(ctx, index, chunk, frame)
        await db.stories.update_one({"_id": story_id}, {"$set": {"media.stock": ctx["stock_picks"]}})
    elif kind in {"all", "visual"} or not frame.exists():
        if (story.get("character_sheet") or {}).get("visuals_stale") or not char_path.exists():
            if (story.get("character_sheet") or {}).get("visuals_stale"):
                char_path.unlink(missing_ok=True)
            await _character_sheet(
                story_id, story, story.get("mode") or "slide",
                (story.get("character_sheet") or {}).get("anchor", ""),
                render_opts.art_style(story, channel))
        visual_prompt = (
            f"STRICT CONTINUITY LOCK — copy every visible character from the reference and this bible exactly: {(story.get('character_sheet') or {}).get('anchor', '')}. "
            f"ART DIRECTION LOCK: {render_opts.art_style(story, channel)}. "
            f"{shots.with_shot(chunk, chunk.get('video_prompt', chunk.get('visual', '')))}. "
            f"{scene_direction.direction(story, chunk)} "
            "Clear subject and readable facial expressions, natural anatomy and hands, strong foreground/midground/background separation, "
            "coherent lighting, rich material detail, cinematic composition, no text, no watermark. Do not redesign identity, clothing, palette, or medium."
        )
        res = {}
        if fresh:
            # a repair after a failed check draws the scene ANEW from the cast portraits (2026-11-12): the studio's
            # stills revision always attaches the failed picture as a reference with "preserve all unmentioned
            # requirements", so the elephant / crowd / duplicate it was meant to remove came back in the redraw
            from services import studio_repair
            ids = chunk.get("cast") or []
            cast_chars = [c for c in story.get("characters") or [] if c.get("id") in ids]
            refs = [studio_repair.portrait(aid, c.get("id"), story) for c in cast_chars]
            if cast_chars and all(refs) and studio_repair.available():
                try:
                    seed = int(time.time()) % 90000 + 31 * index
                    issues = (((story.get("media") or {}).get("frame_qc") or {}).get(str(index)) or {}).get("issues") or []
                    img = await studio_repair.scene(aid, index, refs, _repair_prompts(ctx, index, chunk, cast_chars, issues),
                                                    seed=seed)
                    await _apply_repair(ctx, index, frame, img)
                    res = {"provider": "studio_repair_fresh"}
                    print(f"[pipeline] scene {index + 1} of {aid}: fresh redraw from the cast portraits (no old picture)",
                          flush=True)
                except Exception as e:
                    print(f"[pipeline] fresh redraw of scene {index + 1} failed, studio revision instead: {str(e)[:160]}",
                          flush=True)
        if not res:
            gen_ctx = generation_context.get()
            if gen_ctx.get("job_id"):  # tells the Studio worker to make a new revision (with these comments)
                gen_ctx["regenerate"], gen_ctx["feedback"] = index, notes
            try:
                res = await router.image(visual_prompt, frame, ref_image=char_path if char_path.exists() else None,
                                         session=f"frame-{aid}-{index}-r", query_hint=chunk.get("visual"),
                                         require_reference=True, quality_required=True, segment_index=index)
            finally:
                gen_ctx.pop("regenerate", None)
                gen_ctx.pop("feedback", None)
        if res.get("provider") not in ("procedural",):
            await _save_cost(story_id, "image", media.IMAGE_PRICE)

    retake = 0
    if kind in {"motion", "edit"}:
        if not frame.exists():
            raise RuntimeError("this scene has no approved still yet — render the video first")
        retake = recovery_take or (int(((story.get("media") or {}).get("retakes") or {}).get(str(index), 0)) + 1)
        await db.stories.update_one({"_id": story_id}, {"$set": {f"media.retakes.{index}": retake}})
    if kind == "edit":
        await _edit_frame(ctx, index, chunk, frame, payload or {}, setp)
    if mode != "stock" and kind in {"all", "visual", "edit"}:
        frame_result = await frame_gate(ctx, index, chunk, frame, repair=(kind != "edit"))
        await db.stories.update_one({"_id": story_id}, {"$set": {f"media.frame_qc.{index}": frame_result}})
    cap = await _caption(ctx, index, chunk.get("voiceover", ""), aud, dur)
    clip = MEDIA_ROOT / "clips" / aid / f"{index:02d}.mp4"
    if kind == "voice" and clip.exists() and mode == "clip" and index in ctx["clip_plan"]:
        # keep the animated clip, only swap narration (captions are re-timed by the next full re-render)
        tmp_clip = clip.with_suffix(".voice.mp4")
        await media.run_ffmpeg("ffmpeg", "-y", "-i", str(clip), "-i", str(aud),
                               "-map", "0:v", "-map", "1:a", "-vf", f"tpad=stop_mode=clone:stop_duration={adur + 0.6}",
                               "-c:v", "libx264", "-preset", "fast", "-c:a", "aac",
                               "-b:a", "192k", "-t", str(adur + 0.6), str(tmp_clip))
        tmp_clip.replace(clip)
    elif kind == "edit" and (payload or {}).get("camera_only"):
        await _render_still(ctx, index, chunk, frame, aud, cap, clip, dur)      # camera motion on the still, no GPU
        if index in ctx["clip_plan"]:
            await _record_clip(aid, {"index": index, "engine": "camera", "takes": 0, "status": "fallback", "qc": {},
                                     "reason": "replacement still with camera motion (owner repair)"})
    elif index in ctx["clip_plan"] and kind in {"visual", "all", "motion", "edit"}:
        async def note(text):
            await setp(40, text)
            await set_story_async(story_id, stage=text)
        animation_story = story
        if (payload or {}).get("local_animation"):
            animation_story = {**story, "clip_engine": "studio", "media": {**story["media"], "reuse_raw": []}}
        await animate_segment(animation_story, dict(index=index, chunk=chunk, frame=frame, aud=aud, cap=cap, clip=clip, dur=dur,
                                          voice_volume=_voice_volume, retake=retake,
                                          direction=notes if kind == "motion" else ""),
                              ctx["style"], note=note, ctx=ctx)
    else:
        await _render_still(ctx, index, chunk, frame, aud, cap, clip, dur)

    if str(index) in ctx.get("frame_qc", {}):
        await db.stories.update_one({"_id": story_id}, {"$set": {f"media.frame_qc.{index}": ctx["frame_qc"][str(index)]}})
    if not assemble:
        return
    await setp(70, "Re-stitching")
    final = await _restitch(story, channel, aid, chunks)

    await set_story_async(story_id, **{
        "status": "rendering", "stage": "Verifying corrected video", "media.final_stale": False,
        # versioned like every other rebuild: a director re-stitch kept the old URL and the browser played the cached
        # cut (Arjuna scene 33 still showed the child after the fix, 2026-10-28)
        "media.final": f"/api/media/final/{aid}.mp4?v={int(time.time())}",
        "media.duration_sec": round(media.ffprobe_duration(final), 1),
        "media.audio": [f"/api/media/audio/{aid}/{i:02d}.mp3" for i in range(len(chunks))],
        "media.frames": [f"/api/media/frames/{aid}/{i:02d}.png" for i in range(len(chunks))]})
    if gate:  # a re-made scene must pass the same final gate (it used to go to review even when its QC failed)
        await quality_gate(story_id, allow_repair=False)


AUTO_REPAIR_MAX = int(os.environ.get("AUTO_REPAIR_MAX", "2"))  # round 2 escalates the strategy (auto_repair)


async def quality_gate(story_id: str, content_block: bool = False, allow_repair: bool = True,
                       audit_attempt: int = 0, run_gemini: bool = False, audit_progress=None) -> dict:
    """Final in-build quality gate (services/video_qc) on the finished video. Pass → in review. Fail → one automatic
    repair of the failing scenes (AUTO_REPAIR_MAX), then the gate again; what still fails → needs_rework with reasons.
    content_block: the QA agent already failed the script content (stays needs_rework whatever the video checks say)."""
    from job_queue import enqueue
    from services import video_qc
    story = await _load_story(story_id)
    if not story.get("teaser_of") and not (story.get("script") or {}).get("viral_score") and (story.get("script") or {}).get("chunks"):
        # every video gets a virality v2 score — the owner's Muchukunda package finished without one (2026-10-25)
        try:
            from services import virality
            v = await virality.score(story, (story.get("script") or {}).get("flow"))
            await db.stories.update_one({"_id": story_id}, {"$set": {"script.viral_score": v}})
            story = await _load_story(story_id)
        except Exception as e:
            print(f"[pipeline] virality score unavailable for {story_id}: {str(e)[:160]}", flush=True)
    try:
        rep = await video_qc.run(story)
    except Exception as e:
        print(f"[pipeline] quality gate unavailable: {str(e)[:200]}", flush=True)
        rep = {"ok": False, "score": 0, "blocking": ["verification_error"],
               "checks": [{"name": "verification_error", "ok": False, "blocking": True,
                           "detail": str(e)[:200]}], "repair": {}}
    media_ = story.get("media") or {}
    audit_cut = media_.get("final")
    if (os.getenv("GEMINI_PAID_STILL_REPAIR") == "1" and os.getenv("GEMINI_REPAIR_ENABLED") == "1"
            and audit_cut and not media_.get("final_stale") and story.get("mode") not in {"stock", "stitch"}):
        from tools import free_audit
        if not run_gemini:
            status = "in_review" if rep["ok"] and not (content_block or media_.get("content_block")) else "needs_rework"
            retry = {"final": audit_cut, "attempt": 0, "due_at": utcnow(), "allow_repair": allow_repair}
            pending = {**rep, "ok": False, "final": audit_cut, "gemini_audit_status": "pending",
                       "gemini_audit_profile": free_audit.AUDIT_PROFILE, "checked_at": utcnow().isoformat()}
            await db.stories.update_one({"_id": story_id}, {"$set": {
                "status": status, "stage": "Gemini audit queued", "media.quality": pending, "media.audit_retry": retry}})
            await enqueue("audit_recheck", story_id, "Audit the current final video with Gemini",
                          payload={"final": audit_cut, "attempt": 0})
            return pending
        try:
            async with asyncio.timeout(600):
                options = {"progress": audit_progress} if audit_progress else {}
                await free_audit.check_final(story, rep, MEDIA_ROOT / "final" / f"{story_id}.mp4", **options)
        except Exception as exc:
            rep["gemini_audit_status"] = "unavailable"
            rep["gemini_audit_reason"] = str(exc) if str(exc).startswith("Drive ") else type(exc).__name__
            print(f"[quality gate] free audit unavailable ({type(exc).__name__}); using local checks", flush=True)
        rep["gemini_audit_profile"] = free_audit.AUDIT_PROFILE
    content_block = content_block or bool(media_.get("content_block"))
    if content_block or media_.get("final_stale"):
        reason = "content_review" if content_block else "stale_final"
        rep["ok"] = False
        rep.setdefault("blocking", []).append(reason)
        rep.setdefault("checks", []).append({"name": reason, "ok": False, "blocking": True, "detail": "Correct and rebuild before approval"})
    upd = {"media.quality": {**rep, "final": media_.get("final"), "checked_at": utcnow().isoformat()}, "media.improve_wanted": False}
    if rep.get("gemini_audit_status") == "unavailable" and audit_attempt < 2 and not media_.get("final_stale"):
        from datetime import timedelta
        upd["media.audit_retry"] = {"final": media_.get("final"), "attempt": audit_attempt + 1,
                                    "due_at": utcnow() + timedelta(minutes=20 * (audit_attempt + 1)),
                                    "allow_repair": allow_repair}
    else:
        upd["media.audit_retry"] = None
    if rep.get("gemini_audit_status") == "unavailable" and rep["ok"]:
        # Missing evidence cannot certify the cut. Infrastructure failures do not trigger visual repairs.
        rep["ok"] = False
        rep.setdefault("blocking", []).append("gemini_audit")
        reason = rep.get("gemini_audit_reason") or "No verdict"
        stage = "retry scheduled" if upd.get("media.audit_retry") else "needs attention"
        upd.update(status="in_review", stage=f"Local QC {rep['score']}/100 · Gemini audit incomplete ({reason}) · {stage}")
        upd["media.quality"].update(ok=False, blocking=rep["blocking"])
        await db.stories.update_one({"_id": story_id, "media.final": audit_cut,
                                     "status": {"$nin": ["approved", "published", "rejected"]}}, {"$set": upd})
        return rep
    repairs = int(media_.get("auto_repairs") or 0)
    if rep["ok"]:
        if not content_block and not media_.get("final_stale") and story.get("status") in ("in_review", "needs_rework", "rendering"):
            upd.update(status="in_review", stage=f"Awaiting review · quality {rep['score']}/100")
    else:
        why = "; ".join(f"{c['name']}: {c['detail']}" for c in rep["checks"] if c["blocking"] and not c["ok"])
        todo = rep.get("repair") or {}
        if allow_repair and repairs < AUTO_REPAIR_MAX and any(todo.get(k) for k in ("visual", "voice", "recheck", "text", "motion")):
            upd.update({"status": "needs_rework", "stage": f"Quality gate: {why[:200]} — automatic repair queued",
                        "media.auto_repairs": repairs + 1})
            await db.stories.update_one({"_id": story_id}, {"$set": upd})
            jid = await enqueue("auto_repair", story_id, f"Auto-repair: {story.get('title_english') or story_id}",
                                payload={"repair": todo})
            if not jid:
                # this gate runs INSIDE an auto_repair / improve job of the same story, so the queue refuses a second
                # one (Satrujit's planned narration fix was lost, 2026-11-12): kept here, queued by the autopilot tick
                await db.stories.update_one({"_id": story_id}, {"$set": {"media.repair_wanted": todo}})
            print(f"[pipeline] quality gate failed for {story_id} ({rep['blocking']}) — auto-repair queued: {todo}", flush=True)
            return rep
        upd.update(status="needs_rework", stage=f"Quality gate failed: {why[:300]}")
        # virality below the floor (owner 2026-11-12, option b): the improvement coach rewrites the weakest scenes, the
        # changed scenes are re-made and the round is kept only if the score rises — at most 2 rounds, autopilot
        # scripts only (an owner-supplied or locked script is never rewritten)
        sc_ = story.get("script") or {}
        if allow_repair and "viral_score" in (rep.get("blocking") or []) and story.get("autopilot") \
                and not sc_.get("imported_verbatim") and not sc_.get("owner_locked") \
                and len(story.get("improvements") or []) < 2:
            # queued by the autopilot tick (services/autopilot._queue_improvement), never from here: this gate also runs
            # INSIDE an improve job, where a second improve job for the same story would be refused
            n_ = len(story.get("improvements") or []) + 1
            upd["stage"] = (f"Virality {((sc_.get('viral_score') or {}).get('total'))}/100 below the floor — "
                            f"improvement round {n_}/2 next")
            upd["media.improve_wanted"] = True
            await db.stories.update_one({"_id": story_id}, {"$set": upd})
            print(f"[pipeline] quality gate {story_id}: virality below the floor — improvement round {n_} wanted", flush=True)
            return rep
        # nothing automatic is left for this result: the owner hears it once, with the exact reasons (2026-11-12)
        sig = hashlib.sha1(json.dumps([rep.get("blocking"), rep.get("failed_scenes")], default=str).encode()).hexdigest()[:12]
        sweeps = int(story.get("rework_sweeps") or 0)
        sweep_left = story.get("autopilot") and sweeps < int(os.environ.get("MAX_REWORK_SWEEPS", "2")) \
            and not set(rep.get("blocking") or []) <= {"fact_check", "viral_score"}
        if allow_repair and not sweep_left and media_.get("owner_told") != sig:
            upd["media.owner_told"] = sig
            try:
                import health
                health.telegram(f"🛠 Needs your decision — “{story.get('title_english') or story_id}” (quality "
                                f"{rep['score']}/100) after {repairs} automatic repair round(s)"
                                + (f" and {sweeps} rework sweep(s)" if sweeps else "") + f":\n{why[:600]}\n"
                                f"https://storyforge.driftquant.com/stories/{story_id}")
            except Exception:
                pass
    if not rep["ok"]:
        from services.recovery import plan
        upd["media.recovery"] = plan({**story, "media": {**media_, "quality": rep}})
    await db.stories.update_one({"_id": story_id}, {"$set": upd})
    print(f"[pipeline] quality gate {story_id}: {'PASS' if rep['ok'] else 'FAIL'} {rep['score']}/100 {rep['blocking']}", flush=True)
    try:  # every video's stage-by-stage numbers, compared with the calibrated levels (services/quality_record)
        from services import quality_record
        await quality_record.record(await _load_story(story_id), rep)
    except Exception as e:
        print(f"[pipeline] quality record skipped: {str(e)[:160]}", flush=True)
    return rep


def _gemini_repair_scenes(story, work, edited, overlap, timed=True):
    """The flagged visual / motion scenes Gemini reviews: their place in the final video (timed=True and every clip
    present) and everything the checks found. Owner-edited, lip-synced and motion-transfer scenes stay local (their
    picture or motion is directed). Untimed (out-of-date final): no timestamps — Gemini judges the stills."""
    chunks = story["script"]["chunks"]
    m = story.get("media") or {}
    aid = story["_id"]
    clips = {i: MEDIA_ROOT / "clips" / aid / f"{i:02d}.mp4" for i, chunk in enumerate(chunks) if not chunk.get("excluded")}
    durations = {i: (media.ffprobe_duration(p) if p.is_file() else 0.0) for i, p in clips.items()} if timed else {}
    starts = {}
    if durations and all(durations.values()):
        overlap = min(overlap, min(durations.values()) / 3)
        start = 0.0
        for i, dur in durations.items():
            starts[i] = start
            start += dur - overlap
    names = {c.get("id"): c.get("name") for c in story.get("characters") or []}
    scenes = []
    for i, kind in work:
        chunk = chunks[i] if i < len(chunks) else {}
        if (kind not in {"visual", "motion"} or i in edited or i not in clips or chunk.get("lipsync")
                or chunk.get("motion_ref") or not (MEDIA_ROOT / "frames" / aid / f"{i:02d}.png").is_file()):
            continue
        frame_qc = (m.get("frame_qc") or {}).get(str(i)) or {}
        clip_qc = (m.get("clip_report") or {}).get(str(i)) or {}
        scenes.append({
            "scene": i + 1, **({"start_seconds": round(starts[i], 2), "end_seconds": round(starts[i] + durations[i], 2)}
                               if i in starts else {}),
            "fault": kind, "image_issues": frame_qc.get("issues", []), "clip_issues": frame_qc.get("clip_issues", []),
            "clip_failure": clip_qc.get("reason", ""),
            "cast": [names.get(x) or x for x in chunk.get("cast") or []],
            "cast_looks": scene_direction.direction(story, chunk),
            "still_description": chunk.get("image_prompt") or chunk.get("visual"),
            "motion_description": chunk.get("video_prompt"), "narration": chunk.get("voiceover"),
        })
    return scenes


async def _gemini_still_details(ctx, i, note):
    from services import character_library

    story, chunk = ctx["story"], ctx["chunks"][i]
    cast = scene_direction.cast_chars(story, chunk)
    frame = MEDIA_ROOT / "frames" / ctx["story_id"] / f"{i:02d}.png"
    instruction = (
        f"Edit scene {i + 1} ({ctx['style']}). Fix exactly this: {note['instruction'] or note['problem']}. "
        f"Preserve the scene composition: {note['visual'] or chunk.get('image_prompt') or chunk.get('visual') or ''}. "
        "Keep other faces, poses, costumes, lighting and painting style. No text, captions or logos. "
    )
    refs = []
    names = character_library.keys({"name": "Vishnu", "aliases": ["Narayana", "Hari", "Narayan", "विष्णु"]})
    if any(character_library.keys(c) & names for c in cast):
        canonical = await db.characters.find_one({"_id": "std_vishnu"})
        ref = character_library.portrait_for(canonical or {}, "painterly_cinematic")
        if ref:
            refs.append(ref)
    for char in cast:
        ref = (story.get("library_refs") or {}).get(char.get("id"))
        if ref and ref not in refs and Path(ref).is_file():
            refs.append(ref)
    bible = " ".join(str(c.get("description") or c.get("name") or "") for c in cast)
    # The image endpoint's budget reservation allows a limited prompt and three reference inputs.
    instruction = (instruction + "Approved cast appearance: " + bible).encode()[:3950].decode(errors="ignore")
    return frame, instruction, refs[:3]


async def _apply_gemini_still(cfg, ctx, i, note, link, model, setp, candidate=None):
    """Verify a candidate, replace the still and animate locally, restoring media on failure."""
    from tempfile import TemporaryDirectory
    from services import gemini_repair, vision_qc

    story, aid, chunk = ctx["story"], ctx["story_id"], ctx["chunks"][i]
    frame = MEDIA_ROOT / "frames" / aid / f"{i:02d}.png"
    (MEDIA_ROOT / "tmp").mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="gemini-repair-", dir=MEDIA_ROOT / "tmp") as temp:
        cand = Path(temp) / "still.png"
        if candidate:
            from tools import paid_repair
            shutil.copyfile(candidate, cand)
            image_model = paid_repair.MODEL
        else:
            _, instruction, refs = await _gemini_still_details(ctx, i, note)
            ref_args = {"refs": refs} if refs else {}
            image_model = await gemini_repair.edit_still(cfg, frame, instruction, cand, **ref_args)
        if not image_model or cand.read_bytes() == frame.read_bytes():
            return False
        qc = await vision_qc.frame_check(story, chunk, cand)

        async def quiet(_):
            pass

        stage = await _stage_gate(ctx, i, chunk, cand, quiet, [], repair=False)
        if not qc.get("ok") or not stage.get("ok"):
            print(f"[gemini repair] scene {i + 1}: Gemini still failed QC ({'; '.join(qc.get('issues') or [])[:160]})",
                  flush=True)
            return False
        backup = Path(temp) / "old.png"
        backup.write_bytes(frame.read_bytes())
        clip = MEDIA_ROOT / "clips" / aid / f"{i:02d}.mp4"
        old_clip = Path(temp) / "old.mp4"
        if clip.is_file():
            shutil.copyfile(clip, old_clip)
        cand.replace(frame)
        try:
            args = {"payload": {"local_animation": True}} if os.getenv("GEMINI_PAID_STILL_REPAIR") == "1" else {}
            await regenerate_segment(aid, i, setp, kind="motion", notes="", gate=False, assemble=False, **args)
        except BaseException:
            backup.replace(frame)
            if old_clip.exists():
                old_clip.replace(clip)
            raise
        await db.stories.update_one({"_id": aid}, {"$set": {
            f"media.frame_qc.{i}": {"ok": True, "issues": [], "advisory": qc.get("advisory", []), "attempts": 1,
                                    "actions": [f"Gemini still edit ({image_model}) passed character QC"]},
            f"media.gemini_repair.{i}": {**note, "drive_link": link, "review_model": model, "image_model": image_model,
                                         "applied": "gemini_still", "at": utcnow().isoformat()}}})
    return True


async def _apply_gemini_text(story, i, kind, note, link, model) -> bool:
    """Gemini's corrected description written into scene i (originals kept), so the local repair that follows draws /
    animates from it. A still text must pass frame_text's code checks; a motion text may name only the cast."""
    from services import frame_text
    chunk = story["script"]["chunks"][i]
    upd = {}
    if kind == "visual" and note["visual"]:
        if not frame_text.acceptable(story, chunk, note["visual"], note["crowd"]):
            return False
        before = {k: chunk.get(k) for k in ("image_prompt", "crowd", "frame_text", "video_prompt")}
        frame_text._set(chunk, note["visual"], note["crowd"] or bool(frame_text.extras_named(
            note["visual"], [c.get("name") for c in scene_direction.cast_chars(story, chunk)])))
        upd = {f"script.chunks.{i}.{k}": chunk.get(k) for k in ("image_prompt", "crowd", "frame_text", "video_prompt",
                                                                "video_prompt_original") if k in chunk}
        # the ORIGINAL text is kept: a second repair round must not overwrite it with round 1's Gemini text
        upd[f"script.chunks.{i}.before_gemini"] = {**before, **(chunk.get("before_gemini") or {})}
    elif kind == "motion" and note["motion"]:
        others = [x for x in scene_direction.mentioned(story, note["motion"]) if x not in (chunk.get("cast") or [])]
        if others or len(note["motion"].split()) < 4:
            return False
        upd = {f"script.chunks.{i}.video_prompt": note["motion"],
               f"script.chunks.{i}.before_gemini": {"video_prompt": chunk.get("video_prompt"),
                                                      **(chunk.get("before_gemini") or {})}}
        chunk["video_prompt"] = note["motion"]
    if not upd:
        return False
    upd[f"media.gemini_repair.{i}"] = {**note, "drive_link": link, "review_model": model, "applied": f"{kind}_text",
                                      "at": utcnow().isoformat()}
    await db.stories.update_one({"_id": story["_id"]}, {"$set": upd})
    return True


async def _try_gemini_repairs(story, setp, work, edited):
    """Gemini's part of an automatic repair (GEMINI_REPAIR_ENABLED=1, services/gemini_repair). Returns the scenes it
    finished (Gemini still + local animation); every other scene goes through the existing local repair unchanged —
    with Gemini's corrected description when it gave one. Any failure, no quota, no key → nothing changes."""
    from job_queue import JobCancelled, is_cancelled
    from services import gemini_repair, vision_qc
    from services.generation import generation_context

    completed = set()
    try:
        cfg = gemini_repair.config_for(story)
        m = story.get("media") or {}
        if story.get("mode") in {"stock", "stitch"} or not work:
            return completed
        audit_notes = {}
        if os.getenv("GEMINI_PAID_STILL_REPAIR") == "1" and not m.get("final_stale"):
            for issue in (m.get("quality") or {}).get("audit_issues") or []:
                i = issue["scene"] - 1
                if issue.get("where") not in {"still", "motion"} or i in edited:
                    continue
                note = audit_notes.setdefault(i, {"problem": "", "instruction": "", "visual": "", "motion": "", "crowd": False})
                note["problem"] += " " + str(issue.get("seen", ""))[:400]
                field = "instruction" if issue["where"] == "still" else "motion"
                note[field] += " " + str(issue.get("fix", ""))[:500]
        if not cfg:
            if not audit_notes:
                return completed
            cfg = gemini_repair.Config(str(story.get("owner_id") or ""), 0, str(m.get("paid_repair_id") or ""))
        if not audit_notes and not await gemini_repair.budget_left(cfg):
            return completed
        final = MEDIA_ROOT / "final" / f"{story['_id']}.mp4"
        # a current final: Gemini watches the flagged segments; out of date / missing (a recovery mid-way, Yayati
        # 2026-11-21): it reviews the scenes' current stills — every repair goes through Gemini (owner 2026-11-21)
        fresh = bool(m.get("final")) and not m.get("final_stale") and final.is_file()
        channel = await _load_channel(story)
        opts = render_opts.resolve(story, channel)
        scenes = _gemini_repair_scenes(story, work, edited, _transition(opts), timed=fresh)[:gemini_repair.MAX_SCENES]
        if not scenes:
            return completed
        fresh = fresh and all("start_seconds" in s for s in scenes)
        style = render_opts.art_style(story, channel)
        await setp(5, "Gemini: uploading the finished video to Drive and reviewing the flagged scenes" if fresh
                   else "Gemini: reviewing the flagged scenes' stills (the final video is out of date)")
        notes = {s["scene"] - 1: audit_notes[s["scene"] - 1] for s in scenes if s["scene"] - 1 in audit_notes}
        link, model = "", "free final-video audit"
        pending = [s for s in scenes if s["scene"] - 1 not in notes]
        if pending and cfg.daily_calls and (not notes or await gemini_repair.budget_left(cfg)):
            link = await gemini_repair.drive_link(cfg, final) if fresh else ""
            try:
                stills = {s["scene"]: await asyncio.to_thread(gemini_repair.jpeg, MEDIA_ROOT / "frames" / story["_id"]
                                                              / f"{s['scene'] - 1:02d}.png") for s in pending}
                extra, model = await gemini_repair.review(cfg, final if fresh else None, pending, stills,
                                                          story.get("title_english") or story.get("title") or "", style, link)
                notes.update(extra)
            except JobCancelled:
                raise
            except Exception as exc:
                if not notes:
                    raise
                print(f"[gemini repair] targeted review unavailable ({type(exc).__name__}); retaining audit findings",
                      flush=True)
            finally:
                if link:
                    await gemini_repair.drive_delete(cfg, link)
        print(f"[gemini repair] {story['_id']}: {model} reviewed scenes {[s['scene'] for s in scenes]} "
              f"({'video segments' if fresh else 'stills only'}), fixes for {sorted(i + 1 for i in notes)}; "
              f"drive {'yes' if link else 'no'}", flush=True)
        kinds = dict(work)
        ctx = {"story": story, "story_id": story["_id"], "chunks": story["script"]["chunks"], "opts": opts,
               "style": style}
        job_id = (generation_context.get() or {}).get("job_id")
        paid = os.getenv("GEMINI_PAID_STILL_REPAIR") == "1"
        candidates = {}
        if job_id and is_cancelled(job_id):
            raise JobCancelled()
        if paid and vision_qc.enabled():
            edits = []
            for i, note in notes.items():
                if kinds.get(i) == "visual" and (note["instruction"] or note["visual"] or note["problem"]):
                    try:
                        frame, instruction, refs = await _gemini_still_details(ctx, i, note)
                        edits.append(gemini_repair.paid_edit(cfg, frame, instruction, refs))
                    except (OSError, ValueError):
                        continue
            if edits:
                await setp(5, f"Gemini: preparing {len(edits)} faulty stills for budgeted batch repair")
                candidates = await gemini_repair.edit_stills(edits)
        for i, note in notes.items():
            if job_id and is_cancelled(job_id):
                raise JobCancelled()
            kind = kinds.get(i)
            try:
                if kind == "visual" and vision_qc.enabled() and (i in candidates or (not paid and (note["instruction"] or note["visual"]))):
                    await setp(5, f"Gemini: correcting the still of scene {i + 1}")
                    args = {"candidate": candidates[i]} if i in candidates else {}
                    if await _apply_gemini_still(cfg, ctx, i, note, link, model, setp, **args):
                        completed.add(i)
                        continue
                # no image quota / failed QC: the local redraw draws from Gemini's corrected text
                await _apply_gemini_text(story, i, kind, note, link, model)
            except JobCancelled:
                raise
            except Exception as exc:
                print(f"[gemini repair] scene {i + 1}: local repair as before ({type(exc).__name__}: {str(exc)[:160]})",
                      flush=True)
    except JobCancelled:
        raise
    except Exception as exc:
        print(f"[gemini repair] local repair as before ({type(exc).__name__}: {str(exc)[:200]})", flush=True)
    return completed


async def auto_repair(story_id: str, setp, repair: dict):
    """Re-make the scenes the quality gate failed (fresh still + animation with the scene direction, or new narration),
    then run the gate again without a further repair."""
    from job_queue import JobCancelled

    current = await _load_story(story_id)
    valid = {i for i, c in enumerate((current.get("script") or {}).get("chunks") or []) if not c.get("excluded")}
    repair = {k: sorted(set(v) & valid) if isinstance(v, list) else v for k, v in repair.items()}
    visual, voice = list(repair.get("visual") or []), list(repair.get("voice") or [])
    # a scene the owner edited in the director panel is final (owner 2026-10-27: "restrain from generating images from
    # scratch") — never redrawn by a repair; the gate keeps reporting it
    edited = {int(k) for k in (((await _load_story(story_id)).get("media") or {}).get("image_edits") or {})
              if str(k).isdigit()}
    if edited & set(visual):
        print(f"[pipeline] auto-repair of {story_id}: owner-edited scenes {sorted(i + 1 for i in edited & set(visual))} "
              "are kept as edited", flush=True)
    visual = [i for i in visual if i not in edited]
    recheck = [i for i in (repair.get("recheck") or []) if i not in visual and i not in edited]
    if recheck:  # scenes whose character QC never ran: check them now; only real failures get re-made
        from services import vision_qc
        story = await _load_story(story_id)
        chunks = (story.get("script") or {}).get("chunks") or []
        for i in recheck:
            try:
                qc = await vision_qc.frame_check(story, chunks[i], MEDIA_ROOT / "frames" / story_id / f"{i:02d}.png")
                await db.stories.update_one({"_id": story_id}, {"$set": {f"media.frame_qc.{i}": {
                    "ok": qc["ok"], "issues": qc["issues"], "advisory": qc.get("advisory", []), "attempts": 0,
                    "actions": ["re-checked by auto-repair"]}}})
                if not qc["ok"]:
                    visual.append(i)
            except Exception as e:
                print(f"[pipeline] auto-repair QC re-check of scene {i + 1} failed: {str(e)[:160]}", flush=True)
    rnd = int(((await _load_story(story_id)).get("media") or {}).get("auto_repairs") or 1)
    if rnd >= 2:
        # escalation (owner 2026-10-25: "needs rework" must resolve itself): the same repair twice gives the same
        # result. Round 2 speaks the line ~10 % slower in the SAME voice (a different voice mid-video would jar) and
        # animates with a locked-off camera (strong moves made the clip model bring new people into the frame).
        story = await _load_story(story_id)
        chunks = (story.get("script") or {}).get("chunks") or []
        opts = render_opts.resolve(story, await _load_channel(story))
        for i in voice:
            if i < len(chunks):
                spec = str(chunks[i].get("voice") or opts.get("voice_spec") or "")
                if spec.startswith("edge:") and "rate=" not in spec:
                    chunks[i]["voice"] = spec + ("," if "@" in spec else "@") + "rate=-10%"
        for i in visual:
            if i < len(chunks):
                chunks[i]["camera"] = "static"
        await db.stories.update_one({"_id": story_id}, {"$set": {"script.chunks": chunks}})
        print(f"[pipeline] auto-repair round {rnd} for {story_id}: escalated (slower narration {voice}, static camera {visual})", flush=True)
    # unfinished narration (2026-11-12, no_fragments had no repair: Satrujit, Chand Sadagar, Indra stayed blocked): the
    # line is completed for the picture already drawn, then re-voiced — a redrawn scene re-voices with it ("all")
    fixed = await _complete_fragments(story_id, list(repair.get("text") or []))
    work = [(i, "all" if i in fixed else "visual") for i in visual] \
        + [(i, "voice") for i in sorted((set(voice) | set(fixed)) - set(visual))] \
        + [(i, "motion") for i in (repair.get("motion") or []) if i not in visual]
    gemini_done = set()
    if os.environ.get("GEMINI_REPAIR_ENABLED") == "1" and work:
        current = await _load_story(story_id)
        local_only = edited | set(voice) | set(fixed)
        gemini_done = await _try_gemini_repairs(current, setp, work, local_only)
    n = len(work)
    failures = {}
    unchanged = {}  # scene → why: a redraw that left the old picture (2026-11-12: 11-09/11-11 repairs changed nothing for hours)
    for k, (i, kind) in enumerate(work):
        if i in gemini_done:
            continue
        await setp(5 + int(85 * k / max(1, n)), f"Auto-repair {k + 1}/{n}: scene {i + 1} ({kind})")
        frame = MEDIA_ROOT / "frames" / story_id / f"{i:02d}.png"
        before = hashlib.sha1(frame.read_bytes()).hexdigest() if kind in ("visual", "all") and frame.exists() else None
        try:
            # no free-text notes (2026-11-12): any note makes the studio ask its CPU director model (deepseek-r1:32b,
            # 240 s limit) for an edit plan; under CPU load it timed out on every failing scene of Neelkanth, Upamanyu
            # and Indra (11-09, 11-11), the FAILED decision stays cached, and no scene was redrawn. Empty notes = the
            # studio's deterministic fresh composition, which needs no model.
            await regenerate_segment(story_id, i, setp, kind=kind, notes="", gate=False, fresh=kind in ("visual", "all"), assemble=False)
            if before and frame.exists() and hashlib.sha1(frame.read_bytes()).hexdigest() == before:
                unchanged[i + 1] = "the redraw returned the same picture"
        except JobCancelled:
            raise
        except Exception as e:
            failures[str(i + 1)] = str(e)[:160]
            print(f"[pipeline] auto-repair of scene {i + 1} failed: {str(e)[:200]}", flush=True)
            if before:
                unchanged[i + 1] = str(e)[:160]
    if unchanged:
        s_ = await _load_story(story_id)
        msg = (f"⚠️ Auto-repair of “{s_.get('title_english') or story_id}”: no new picture for scenes "
               f"{sorted(unchanged)} — {next(iter(unchanged.values()))}")
        print(f"[pipeline] {msg}", flush=True)
        await db.stories.update_one({"_id": story_id}, {"$set": {"media.repair_unchanged": {str(k): v for k, v in unchanged.items()}}})
        try:
            import health
            health.telegram(msg)
        except Exception:
            pass
    if work:
        current = await _load_story(story_id)
        final = await _restitch(current, await _load_channel(current), story_id, current["script"]["chunks"])
        await set_story_async(story_id, **{
            "status": "rendering", "stage": "Verifying repaired video",
            "media.final": f"/api/media/final/{story_id}.mp4?v={time.time_ns()}",
            "media.final_stale": bool(failures), "media.repair_errors": failures,
            "media.duration_sec": round(media.ffprobe_duration(final), 1)})
    report = await quality_gate(story_id, allow_repair=True)   # bounded by AUTO_REPAIR_MAX rounds (media.auto_repairs)


# a clause that needs its main sentence: "जब राजा ने देखा," — never closed with a full stop
SUBORDINATE_START = r"^(?:जब|यदि|अगर|क्योंकि|जैसे ही|ताकि|हालांकि|हालाँकि|चूंकि|चूँकि|जो|जिस|जिसे|जिसने|जहाँ|जहां)\b"


async def _complete_fragments(story_id: str, idx: list) -> list:
    """Narration lines left unfinished ("…के अनुसार,") rewritten as one or two complete sentences telling the moment the
    scene's picture already shows — the picture stays. Kept only if it ends a sentence, has 6-35 words and repeats no
    other line. Returns the scene indexes whose narration changed (they need new audio); a complete sentence that only
    ends in a stray comma gets its end mark corrected and needs none."""
    import difflib
    from services import director
    if not idx:
        return []
    story = await _load_story(story_id)
    chunks = (story.get("script") or {}).get("chunks") or []
    done = []
    for i in idx:
        if not 0 <= i < len(chunks):
            continue
        ch = chunks[i]
        old = str(ch.get("voiceover") or "").strip()
        if old and old[-1] not in ",;:—–-" and len(old.split()) >= 4:
            continue  # no longer a fragment (fixed by an earlier round): never rewrite a finished line
        body = old.rstrip(",;:—–- ").strip()
        if old and old[-1] in ",;:—–-" and len(body.split()) >= 8 and not re.match(SUBORDINATE_START, body):
            # a whole sentence that only ends in a stray comma (the local writer's style; Satrujit 7 scenes): the audio
            # already speaks the full sentence — only the text's end mark is corrected, nothing is re-voiced
            await db.stories.update_one({"_id": story_id}, {"$set": {f"script.chunks.{i}.voiceover": body + "।",
                                                                     f"script.chunks.{i}.voiceover_before_fix": old}})
            chunks[i]["voiceover"] = body + "।"
            print(f"[pipeline] scene {i + 1} of {story_id}: stray end comma corrected (narration unchanged)", flush=True)
            continue
        nxt = str(chunks[i + 1].get("voiceover") or "") if i + 1 < len(chunks) else ""
        prev = str(chunks[i - 1].get("voiceover") or "") if i > 0 else ""
        prompt = (f"Scene picture: {ch.get('image_prompt') or ch.get('visual') or ''}\n"
                  f"Previous narration: {prev}\nThis scene's narration (UNFINISHED): {old}\nNext narration: {nxt}\n\n"
                  "Rewrite ONLY this scene's narration as one or two complete, natural spoken Hindi sentences in Devanagari "
                  "(10-30 words) that tell exactly the moment in the picture and lead into the next narration. Do not repeat "
                  "the previous or next narration, no moral, no English words. "
                  'Return ONLY JSON: {"voiceover": ""}')
        try:
            data = await director.ask(prompt, local_session="rewrite")
            new = str((data or {}).get("voiceover") or "").strip()
        except Exception as e:
            print(f"[pipeline] narration completion of scene {i + 1} failed: {str(e)[:160]}", flush=True)
            continue
        others = [str(c.get("voiceover") or "") for j, c in enumerate(chunks) if j != i]
        if not new or new[-1] not in ".!?।॥" or not 6 <= len(new.split()) <= 35 \
                or any(difflib.SequenceMatcher(None, new, o).ratio() > 0.7 for o in others if o):
            print(f"[pipeline] narration completion of scene {i + 1} rejected: {new[:80]!r}", flush=True)
            continue
        await db.stories.update_one({"_id": story_id}, {"$set": {f"script.chunks.{i}.voiceover": new,
                                                                 f"script.chunks.{i}.voiceover_before_fix": old}})
        chunks[i]["voiceover"] = new
        done.append(i)
        print(f"[pipeline] completed the unfinished narration of scene {i + 1} of {story_id}", flush=True)
    return done


async def apply_review_edits(story_id: str, notes: str, setp):
    story = await _load_story(story_id)
    channel = await _load_channel(story)
    chunks = (story.get("script") or {}).get("chunks") or []
    if not chunks:
        raise RuntimeError("story has no script to edit")
    await set_story_async(story_id, stage="Applying requested edits", status="rendering", error="")
    await setp(15, "Reading review notes")
    suggestion, cost = await agents.apply_review_edits(story, channel, notes)
    await _save_cost(story_id, "llm", cost)
    changed = set()
    for edit in suggestion.get("edits") or []:
        try:
            idx = int(edit.get("index", -1))
        except (TypeError, ValueError):
            continue
        if 0 <= idx < len(chunks):
            for key in ("voiceover", "visual", "video_prompt", "camera", "shot", "emotion"):
                if edit.get(key) is not None:
                    chunks[idx][key] = str(edit[key])[:2500]
                    changed.add(idx)
            if isinstance(edit.get("sfx"), list):
                chunks[idx]["sfx"] = [str(t) for t in edit["sfx"]][:2]
    _invalidate_caches(story_id, changed)
    script = story.get("script") or {}
    script["chunks"] = chunks
    await setp(80, f"Updated {len(changed)} segment(s)")
    await db.stories.update_one({"_id": story_id}, {"$set": {
        "script": script,
        "status": "edits_requested",
        "stage": suggestion.get("summary") or "Edits applied — ready to re-render",
        "review_notes": notes,
        "updated_at": utcnow(),
    }, "$push": {"edit_requests": {
        "notes": notes, "summary": suggestion.get("summary", ""),
        "segments": sorted(changed), "at": utcnow(),
    }}})


EDIT_OPS = {
    # an EDIT of the given picture, never a new one (owner 2026-10-27: "make only the change directed in the director")
    "edit": ("This is an edit of the given picture, not a new picture. Make only this change: {prompt}. Do not redraw, "
             "restyle or re-imagine anything else — every figure, face, costume, pose and position, the background, the "
             "lighting, the composition and the art style stay exactly as they are."),
    "background": ("Replace only the background with: {prompt}. Keep every figure exactly as it is — same faces, bodies, "
                   "costumes, poses, positions and scale — and match the lighting of the new background."),
    "relight": ("Relight the scene: {prompt}. Keep every figure, face, costume, pose, object and the composition exactly the "
                "same; change only the light, shadows and colour mood."),
    "inpaint": "{prompt}",
    # asset library (services/assets): the library picture is a reference image after the still
    "background_ref": ("Replace only the background with the place shown in the second reference image{prompt}. Keep every "
                       "figure exactly as it is — same faces, bodies, costumes, poses, positions and scale — and match the "
                       "lighting to the new background."),
}


async def _edit_frame(ctx, i, chunk, frame: Path, payload: dict, setp=None):
    """Scene image edit (roadmap #8) on the studio GPU with the stills model (FLUX.2 klein): instruction edit of the
    approved still (edit / background / relight) or a masked re-render of a box (inpaint). The previous still is kept
    as <frame>.prev.png (undo)."""
    from services import studio_repair
    op = str(payload.get("op") or "edit")
    text = str(payload.get("prompt") or "").strip()[:800]
    if op == "apply":   # an already reviewed still (apply_stills). A copy, never a swap: a job re-run after an API
        src = Path(payload["still"])                    # restart must not bring the old picture back
        if not src.is_file():
            raise RuntimeError(f"reviewed still missing: {src.name}")
        if frame.read_bytes() != src.read_bytes():
            shutil.copyfile(frame, frame.with_suffix(".prev.png"))
            tmp = frame.with_suffix(".apply.png")
            shutil.copyfile(src, tmp)
            tmp.replace(frame)
            for side in frame.parent.glob(f"{frame.name}.*.json"):
                side.unlink(missing_ok=True)
            sid = ctx["story"]["_id"]
            await db.stories.update_one({"_id": sid}, {"$push": {f"media.image_edits.{i}": {
                "op": "apply", "prompt": "reviewed replacement still", "box": None, "asset_id": "", "source": str(src),
                "at": utcnow().isoformat(), "prev_url": f"/api/media/frames/{sid}/{i:02d}.prev.png"}}})
        return
    if op == "undo":  # director undo: the still from before the last image edit comes back (a swap, so undo is undoable)
        from services.generation import record_event
        prev = frame.with_suffix(".prev.png")
        if not prev.is_file():
            raise RuntimeError("no earlier image of this scene to go back to")
        tmp = frame.with_suffix(".undo.png")
        shutil.copyfile(prev, tmp)
        shutil.copyfile(frame, prev)
        tmp.replace(frame)
        for side in frame.parent.glob(f"{frame.name}.*.json"):  # QC / motion caches belong to the undone image
            side.unlink(missing_ok=True)
        sid = ctx["story"]["_id"]
        await db.stories.update_one({"_id": sid}, {"$push": {f"media.image_edits.{i}": {
            "op": "undo", "prompt": "back to the image before the last edit", "box": None, "asset_id": "",
            "at": utcnow().isoformat(), "prev_url": f"/api/media/frames/{sid}/{i:02d}.prev.png"}}})
        await record_event("image_edit", "studio", "succeeded", "Director undo: image before the last edit restored", segment=i)
        return
    asset = None
    if payload.get("asset_id"):
        asset = await db.assets.find_one({"_id": payload["asset_id"]})
        if not asset or not Path(asset.get("path") or "").is_file():
            raise RuntimeError("library asset not found")
    if op not in EDIT_OPS or (not text and not asset) or (op == "background_ref" and not asset):
        raise RuntimeError("image edit needs an op (edit|background|relight|inpaint|background_ref) and a prompt or library asset")
    if asset and op == "inpaint" and not text:
        text = f"{asset['subject']}, matching the scene's style, light and perspective"
    box = payload.get("box") if op == "inpaint" else None
    if op == "inpaint" and not (isinstance(box, list) and len(box) == 4):
        raise RuntimeError("inpaint needs a box [x1, y1, x2, y2] (0-1000)")
    story = ctx["story"]
    cast = [c for c in story.get("characters") or [] if c.get("id") in (chunk.get("cast") or [])]
    portraits = [p for p in (studio_repair.portrait(story["_id"], c.get("id"), story) for c in cast) if p]
    instruction = EDIT_OPS[op].format(prompt=(f" ({text})" if op == "background_ref" and text else text))
    if op != "inpaint":
        # the lock describes the PICTURE, never the character bible (relight once turned blue-skinned Shiva brown,
        # 2026-10-21). Built from the bible it re-described the cast: with the scene still cast as young Yayati
        # ("35 years old … black beard") "make the old king's beard white" redrew him as a young man (2026-10-27)
        instruction += (" Apart from the requested change, keep every figure exactly as it appears in this image — the "
                        "same face, age, hair, beard and moustache, skin colour, number of arms, costume, jewellery and "
                        "pose; add nobody and remove nobody.")
    if asset:  # background_ref: the plate after the still; inpaint: the element as the box's reference
        portraits = [Path(asset["path"])] if op == "background_ref" else [Path(asset["path"])] + portraits
    if setp:
        await setp(20, f"Editing scene {i + 1} ({op}) on the studio GPU")
    await set_story_async(story["_id"], stage=f"Scene {i + 1}: image edit ({op})")
    seed = int(hashlib.sha256(f"{story['_id']}:{i}:edit:{text}:{op}:{payload.get('asset_id', '')}".encode()).hexdigest()[:8], 16)
    from services.generation import record_event
    try:
        out = await studio_repair.edit(story["_id"], i, frame, instruction, seed, box=box,
                                       portraits=portraits if op in ("inpaint", "background_ref") else [])
    except Exception as e:
        # director edits were invisible in the generation diagnostics (2026-10-27)
        await record_event("image_edit", "studio", "failed", f"Director image edit ({op}): {text[:200]}", error=e, segment=i)
        raise
    prev = frame.with_suffix(".prev.png")
    shutil.copyfile(frame, prev)
    tmp = frame.with_suffix(".edit.png")
    shutil.copyfile(out, tmp)
    tmp.replace(frame)
    for side in frame.parent.glob(f"{frame.name}.*.json"):  # QC / motion caches belong to the old image
        side.unlink(missing_ok=True)
    edits = {"op": op, "prompt": text, "box": box, "asset_id": payload.get("asset_id", ""), "at": utcnow().isoformat(), "source": str(out),
             "prev_url": f"/api/media/frames/{story['_id']}/{i:02d}.prev.png"}
    await db.stories.update_one({"_id": story["_id"]}, {"$push": {f"media.image_edits.{i}": edits}})
    await record_event("image_edit", "studio", "succeeded", f"Director image edit ({op}): {text[:200]}", segment=i)


def _included_clips(aid: str, chunks: list) -> list:
    """Segment clips in order, without the segments the owner excluded (chunk "excluded": true — owner 2026-10-25:
    a box on each segment to include / exclude it and re-compile the video)."""
    out = [MEDIA_ROOT / "clips" / aid / f"{i:02d}.mp4" for i, c in enumerate(chunks) if not c.get("excluded")]
    missing = [p.name for p in out if not p.is_file()]
    if not out or missing:
        raise RuntimeError(f"Cannot assemble final: missing included clips {missing}" if missing else "No included scenes")
    return out


async def apply_stills(story_id: str, items: list, setp, *, auto_followup=False):
    """Several reviewed replacement stills in ONE job: each scene re-made, then one stitch and one final gate
    (2026-11-22: one job per scene re-stitched and re-gated the whole video every time, 4-7 min a scene).
    items = [{"index", "still", "camera_only"}]; no items = only the stitch and the gate."""
    for it in items:
        await regenerate_segment(story_id, int(it["index"]), setp, kind="edit", gate=False, assemble=False,
                                 payload={"op": "apply", "still": it["still"], "camera_only": bool(it.get("camera_only"))})
    if auto_followup:
        await recompile(story_id, setp, allow_repair=True)
    else:
        await recompile(story_id, setp)


async def recompile(story_id: str, setp, *, allow_repair=False, audit_now=False):
    """Rebuild the final video from the existing segment clips (nothing is regenerated), honouring excluded segments;
    the video goes back to review and through the final gate."""
    story = await _load_story(story_id)
    channel = await _load_channel(story)
    from services import licensing
    licensing.set_for(channel)
    opts = render_opts.resolve(story, channel)
    media.set_canvas(opts["aspect"])
    chunks = (story.get("script") or {}).get("chunks") or []
    keep = [i for i, c in enumerate(chunks) if not (c or {}).get("excluded")]
    if not keep:
        raise RuntimeError("every segment is excluded — include at least one")
    await set_story_async(story_id, status="rendering", stage=f"Re-compiling from {len(keep)} of {len(chunks)} segments")
    await setp(20, f"Re-compiling {len(keep)} of {len(chunks)} segments")
    final = await _restitch(story, channel, story_id, chunks)
    await setp(80, "Thumbnail")
    thumb = MEDIA_ROOT / "thumbs" / f"{story_id}.jpg"
    await media.run_ffmpeg("ffmpeg", "-y", "-ss", "0.5", "-i", str(final), "-frames:v", "1", "-q:v", "3", str(thumb))
    await db.stories.update_one({"_id": story_id}, {"$set": {
        "media.final": f"/api/media/final/{story_id}.mp4?v={int(time.time())}",   # browsers fetch the new cut
        "media.duration_sec": round(media.ffprobe_duration(final), 1), "media.recompiled_at": utcnow().isoformat(),
        "media.excluded": [i for i, c in enumerate(chunks) if (c or {}).get("excluded")],
        "status": "rendering", "stage": "Verifying recompiled video", "media.final_stale": False}})
    if audit_now:
        return await quality_gate(story_id, allow_repair=False, run_gemini=True, audit_progress=setp)
    await quality_gate(story_id, allow_repair=allow_repair)


async def _restitch(story, channel, aid, chunks):
    """Re-concat the INCLUDED segment clips → music mix → tagline → end card. Returns the final path."""
    clips = _included_clips(aid, chunks)
    main = MEDIA_ROOT / "final" / f"{aid}_main.mp4"
    opts = render_opts.resolve(story, channel)
    await media.concat_clips(clips, main, transition=_transition(opts), grade=_grade(opts))
    mixed = MEDIA_ROOT / "final" / f"{aid}_mix.mp4"
    await _music_mix(story, channel, opts, main, mixed)
    end_clip = await _end_card(channel, aid)
    final = MEDIA_ROOT / "final" / f"{aid}.mp4"
    ending = await _ending_clips(story, channel, opts, aid)
    await media.concat_clips([mixed] + ending + [end_clip], final)
    await _watermark(final, channel)
    for inter in (main, mixed):  # intermediates are rebuildable
        Path(inter).unlink(missing_ok=True)
    return final


def _dup_lines(chunks) -> list:
    """Pairs of scenes whose narration is the same or near-identical (difflib > 0.8)."""
    import difflib
    vo = [str(c.get("voiceover") or "").strip() for c in chunks or []]
    return [(i, j) for i in range(len(vo)) for j in range(i + 1, len(vo))
            if vo[i] and vo[j] and difflib.SequenceMatcher(None, vo[i], vo[j]).ratio() > 0.8]


def _script_hash(story) -> str:
    import hashlib
    import json as _json
    ch = [{k: c.get(k) for k in ("voiceover", "visual", "video_prompt", "cast")} for c in (story.get("script") or {}).get("chunks") or []]
    return hashlib.sha1(_json.dumps(ch, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _prepared(story) -> bool:
    """prepare_script() finished this exact script (fact check, storyline gate, viral tune) ahead of its render."""
    ed = (story.get("script") or {}).get("editor") or {}
    return bool(ed.get("prepared_hash")) and ed.get("prepared_hash") == _script_hash(story) \
        and ed.get("factual_ok") is not False and not ed.get("unavailable")


def _fact_gate(story: dict, editor: dict):
    """The fact check still fails after its second correction pass → the script is rejected BEFORE anything is drawn
    (2026-11-11: Neelkanth and Adhika rendered ~11 h each and were blocked at the final gate for exactly this). The
    autopilot then writes one fresh script; a second failure drops the topic (Telegram). No owner action needed."""
    if editor.get("factual_ok") is False and not editor.get("unavailable"):
        errs = [f for f in (editor.get("fact_errors") or []) if isinstance(f, dict)]
        notes = ("; ".join(f"scene {int(f.get('index', -1)) + 1}: {f.get('wrong')} (source: {f.get('source_says')})"
                           for f in errs[:3] if isinstance(f, dict))
                 or "; ".join(str(n) for n in (editor.get("editor_notes") or [])[:3]) or "the editor still flags facts")
        raise StoryRejected(f"fact check failed after two correction passes: {notes}"[:300])


async def prepare_script(story_id: str, setp) -> bool:
    """The CPU part of a render, run AHEAD of it while another video uses the GPU (owner 2026-11-07: "ensure the GPU
    never remains idle … parallely keep stories ready"): fact check + editor, storyline gate, viral tune — 2-3 h on the
    CPU that used to run inside the render, one render at a time, with the GPU idle. The render then starts drawing at
    once (produce_video skips a _prepared script). Same steps and outcomes as in produce_video; StoryRejected propagates."""
    story = await _load_story(story_id)
    if not ((story.get("script") or {}).get("chunks")):
        return False

    async def set_story(**kw):
        await set_story_async(story_id, **kw)
    if (story.get("script") or {}).get("imported_verbatim") or _editor_approved(story) or _prepared(story) \
            or _script_voiced(story):
        return await _prepare_frames(story_id, story, set_story, setp)  # the still texts may still be missing
    channel = await _load_channel(story)
    await setp(5, "Preparing the script ahead of its render: fact check & editor pass")
    chunks, editor = await _editor_pass(story_id, story, channel, set_story)
    if editor.get("factual_ok") is False:
        await setp(30, "Fact check found errors — second correction pass")
        chunks, editor = await _editor_pass(story_id, story, channel, set_story)
        story["script"].setdefault("editor", {})["second_pass"] = True
        _fact_gate(story, editor)
    await setp(55, "Storyline check")
    await _story_gate(story_id, story, set_story, setp)
    await setp(75, "Virality tuning")
    await _viral_tune(story_id, story, channel, set_story, setp)
    ed = story["script"].setdefault("editor", {})
    if ed.get("factual_ok") is not False:
        ed["approved_hash"] = ed["prepared_hash"] = _script_hash(story)
    await set_story(script=story["script"])
    print(f"[pipeline] script prepared ahead of render for {story_id}: factual_ok={ed.get('factual_ok')}", flush=True)
    await _prepare_frames(story_id, story, set_story, setp)
    return _prepared(story)


def frames_pending(story) -> bool:
    """Scenes still without their still-image text (frame_text) and nothing drawn yet."""
    from services import frame_text
    if os.environ.get("FRAME_TEXT", "1") != "1" or any((MEDIA_ROOT / "frames" / story["_id"]).glob("[0-9][0-9].png")) \
            or (story.get("script") or {}).get("history"):
        return False
    # a scene the writer could not do (frame_text_tried) keeps its original text, as inside a render — not pending, or
    # the autopilot re-queued the same prepare every 20 min (Kapila scenes 8 and 13, 2026-11-12)
    return any(isinstance(ch, dict) and frame_text._source(ch) and frame_text.VERSION not in
               (ch.get("frame_text"), ch.get("frame_text_tried"))
               for ch in ((story.get("script") or {}).get("chunks") or [])[:MAX_SCENES])


async def _prepare_frames(story_id, story, set_story, setp) -> bool:
    """The still-image text of every scene (frame_text) AHEAD of the render (owner 2026-11-12: "keep gpu busy"): without
    Gemini the local writer takes an hour or more for a long video, and inside the render it held the render slot while
    the GPU stood idle (Virasena 11-12; the Neelkanth repair waited behind it). Same steps, same order as produce_video
    (sentence re-join, cast reconcile, frame text), which then finds them done. Re-join and reconcile only move text
    and casts mechanically, so a fact-checked script keeps its approval (its hashes follow)."""
    if not frames_pending(story):
        return False
    from services import frame_text, multishot
    all_chunks = story["script"]["chunks"]
    ed = story["script"].setdefault("editor", {})
    before = _script_hash(story)
    n = multishot.rejoin_fragments(all_chunks)
    fixed = scene_direction.reconcile_cast(story, story["script"]["chunks"][:MAX_SCENES])
    if n or fixed:
        after = _script_hash(story)
        for k in ("approved_hash", "prepared_hash"):
            if ed.get(k) == before:
                ed[k] = after
    chunks = story["script"]["chunks"][:MAX_SCENES]
    await setp(85, "Writing one still-image moment per scene, ahead of the render")
    done = await frame_text.apply(story, chunks)
    for ch in chunks:
        if isinstance(ch, dict) and ch.get("frame_text") != frame_text.VERSION:
            ch["frame_text_tried"] = frame_text.VERSION
    await set_story(script=story["script"])
    print(f"[pipeline] still texts prepared ahead of render for {story_id}: {len(done)} scene(s), "
          f"{n} re-join(s), cast reconciled in {len(fixed)}", flush=True)
    return True


def _script_voiced(story) -> bool:
    """The script passed the fact check once and most scenes already have recorded narration (a render being retried)."""
    ed = (story.get("script") or {}).get("editor") or {}
    if ed.get("factual_ok") is not True or not ed.get("approved_hash") or ed.get("unavailable"):
        return False
    n = len((story.get("script") or {}).get("chunks") or [])
    aud = MEDIA_ROOT / "audio" / story["_id"]
    return n > 0 and sum(1 for i in range(n) if _audio_ok(aud / f"{i:02d}.mp3")) >= 0.8 * n


def _editor_approved(story) -> bool:
    ed = (story.get("script") or {}).get("editor") or {}
    vs = ((story.get("script") or {}).get("viral_score") or {}).get("total") or 0
    return (ed.get("approved_hash") == _script_hash(story) and ed.get("factual_ok") is not False
            and not ed.get("unavailable") and vs >= VIRAL_MIN)


async def _auto_fix_script(story_id, story, set_story, setp):
    """Rewrite ONLY the defective scenes before anything is drawn (owner 2026-10-23): a preaching tail (sermon padding),
    the later copy of a repeated line, unfinished sentences. One bounded pass; the rest of the story is the context.
    Runs inside the render job, so nothing else writes the script meanwhile (a separate rewrite was overwritten by a
    render's editor pass)."""
    import difflib
    import tasks
    from services import agents, director
    chunks = story["script"]["chunks"]
    q = tasks._script_quality_issues(story["script"], int(story.get("target_seconds") or 90))
    spans = []
    lesson_beats = [i for i, c in enumerate(chunks) if str(c.get("beat") or "").lower() == "lesson"]
    extra_lessons = lesson_beats[:-2] if len(lesson_beats) > 2 else []
    if q.get("sermon_padding") or extra_lessons:
        keep_tail = 2  # the lesson line and the call to follow stay
        idx = [i for i in list(q.get("sermon_padding") or []) + extra_lessons if i < len(chunks) - keep_tail]
        if idx:
            spans.append((min(idx), len(chunks) - keep_tail - 1, "Replace the preaching with more STORY: authentic later "
                          "episodes or consequences of this legend, shown as events, building to the final lesson."))
    for a, b, _ in q.get("duplicate_voiceovers") or []:
        spans.append((b, b, f"Scene {b + 1} repeated scene {a + 1}; tell the next event of the story instead."))
    for i in q.get("fragments") or []:
        spans.append((i, i, f"Scene {i + 1} was an unfinished sentence; tell that moment in one or two complete sentences."))
    for i in q.get("meta_narration") or []:
        spans.append((i, i, f"Scene {i + 1} talked about the screen, camera, narrator or viewers, or mixed in English words; "
                            "tell that moment of the story itself, entirely in Hindi."))
    if not spans:
        return
    merged = []
    for lo, hi, why in sorted(spans):
        if merged and lo <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi), merged[-1][2] + " " + why)
        else:
            merged.append((lo, hi, why))
    for lo, hi, why in merged[:4]:
        await setp(3, f"Fixing scenes {lo + 1}-{hi + 1} before drawing ({why[:60]})")
        try:
            new = await agents.rewrite_scenes(story, lo, hi, why)
            others = [c.get("voiceover", "") for i, c in enumerate(chunks) if not lo <= i <= hi]
            if any(difflib.SequenceMatcher(None, n["voiceover"], o).ratio() > 0.7 for n in new for o in others) \
                    or any(tasks.SERMON.search(n["voiceover"]) for n in new):
                print(f"[pipeline] auto-fix of scenes {lo + 1}-{hi + 1} rejected (repeats or preaches)", flush=True)
                continue
            await director.storyboard(story, new)
            scene_direction.reconcile_cast(story, new)
            for k, n in enumerate(new):
                old = chunks[lo + k]
                chunks[lo + k] = {**{x: old.get(x) for x in ("emotion", "camera") if old.get(x)}, **n}
            _invalidate_caches(story_id, set(range(lo, hi + 1)))
            print(f"[pipeline] auto-fixed scenes {lo + 1}-{hi + 1} of {story_id}", flush=True)
        except Exception as e:
            print(f"[pipeline] auto-fix of scenes {lo + 1}-{hi + 1} failed: {str(e)[:160]}", flush=True)
    story["script"]["chunks"] = chunks
    await set_story(script=story["script"])


class StoryRejected(RuntimeError):
    """The storyline is broken beyond a targeted fix: the story goes back for a fresh script, nothing is rendered."""


class StoryHeld(RuntimeError):
    """The render contract failed before any scene was drawn (services/preflight) and one repair did not fix it: the
    story waits with the exact reasons instead of being drawn wrong. The script is kept."""
    def __init__(self, problems: list):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


async def _story_gate(story_id, story, set_story, setp, fix: bool = True):
    """Storyline flow + calibrated virality before anything is drawn (owner 2026-10-23: Muchukunda had no sequence,
    repeated narration and still scored 95). A flow problem gets ONE targeted rewrite of the affected scenes (<= 12),
    kept only if the re-check passes (else the original scenes return); a single repeated line left over is a review
    note; anything worse → StoryRejected (the autopilot writes a fresh script once). Stores script.flow and
    script.viral_score (virality v2)."""
    from services import agents, director, virality
    if fix:
        await _auto_fix_script(story_id, story, set_story, setp)
    await setp(3, "Storyline check")
    if os.environ.get("STORY_FLOW_GATE", "1") == "0":
        flow = {"ok": True, "problems": [], "skipped": "STORY_FLOW_GATE=0"}
    else:
        flow = await agents.story_flow_check(story)
    if not flow["ok"] and fix:
        scenes = sorted({int(n) for p in flow["problems"] for n in p.get("scenes") or [] if str(n).isdigit()})
        chunks = story["script"]["chunks"]
        if scenes and scenes[-1] - scenes[0] < 12:
            lo, hi = max(1, scenes[0]) - 1, min(len(chunks), scenes[-1]) - 1
            await setp(3, f"Storyline problems in scenes {lo + 1}-{hi + 1}: targeted rewrite")
            why = "; ".join(f"{p.get('type')} {p.get('scenes')}: {p.get('detail')}" for p in flow["problems"])[:900]
            import copy
            before = copy.deepcopy(chunks)
            try:
                new = await agents.rewrite_scenes(story, lo, hi, f"Fix these storyline problems so the whole story "
                                                                 f"plays in the right order with no repetition: {why}")
                await director.storyboard(story, new)
                scene_direction.reconcile_cast(story, new)
                for k, n in enumerate(new):
                    old = chunks[lo + k]
                    chunks[lo + k] = {**{x: old.get(x) for x in ("emotion", "camera") if old.get(x)}, **n}
                story["script"]["chunks"] = chunks
                fixed = await agents.story_flow_check(story)
                print(f"[pipeline] storyline fix {story_id} scenes {lo + 1}-{hi + 1}: ok={fixed['ok']}", flush=True)
                if fixed["ok"]:
                    flow = fixed
                    _invalidate_caches(story_id, set(range(lo, hi + 1)))
                else:
                    # a rewrite that does not pass is thrown away (2026-10-26: Savitri's 24-27 rewrite dropped Yama's
                    # release and the return to the banyan tree, created a new repeat, and was saved with the rejection)
                    story["script"]["chunks"] = before
                    print(f"[pipeline] storyline fix {story_id} reverted: {[(p['type'], p['scenes']) for p in fixed['problems']]}", flush=True)
            except Exception as e:
                story["script"]["chunks"] = before
                print(f"[pipeline] storyline fix failed for {story_id}: {str(e)[:160]}", flush=True)
    if not flow["ok"] and len(flow["problems"]) == 1 and flow["problems"][0]["type"] == "repeated":
        # one repeated line is a review note, not a rejected video: the confirmer is ~90 % right per pair, and a whole
        # re-script costs hours (owner 2026-10-26: "the script seems fine of savitri still being held"). Retold
        # sections, missing events and two or more repeats still block.
        flow = {**flow, "ok": True, "notes": list(flow.get("notes") or []) + [{**flow["problems"][0], "minor": True}],
                "problems": []}
    if not flow["ok"] and len(flow["problems"]) == 1 and flow["problems"][0]["type"] == "missing":
        # one missing MINOR event is a review note too (2026-11-11: Prahlad was rejected for one episode of five
        # attempts on his life); a missing climax/ending (the last three events) or two missing events still block
        events = list(flow.get("events") or [])
        gone = str(flow["problems"][0].get("detail") or "").replace("never tells ", "").strip().strip("'\"")
        if events and gone and gone not in events[-3:]:
            flow = {**flow, "ok": True, "notes": list(flow.get("notes") or []) + [{**flow["problems"][0], "minor": True}],
                    "problems": []}
    story["script"]["flow"] = {**flow, "version": agents.FLOW_EVENTS_VERSION}
    v = await virality.score(story, flow)
    story["script"]["viral_score"] = v
    await set_story(script=story["script"])
    print(f"[pipeline] story gate {story_id}: flow ok={flow['ok']} virality={v['total']} {v['components']} caps={v['caps']}", flush=True)
    if fix and not flow["ok"]:
        # name the event for "missing" (it has no scenes: the message read "missing []")
        raise StoryRejected("storyline: " + "; ".join(
            f"{p.get('type')} {p.get('scenes') or p.get('detail', '')}" for p in flow["problems"])[:300])


# ================= virality tune (before any rendering) =================
VIRAL_MIN = int(os.environ.get("VIRAL_MIN", "85"))


async def _viral_tune(story_id, story, channel, set_story, setp):
    """Owner 2026-10-22: every video must reach a virality score of 85 — by correcting only what is weak, never by
    regenerating. Below VIRAL_MIN the coach edits the weakest scope (≤3 scenes and/or the hook, text only), the editor
    re-scores and fact-checks; a round is kept only when the score rises and the facts hold. ≤2 rounds, once per script.
    Runs before stills/clips exist, so a round costs two LLM calls; edited scenes alone lose their cached media."""
    import json as _json
    sc = story.get("script") or {}
    vs = (sc.get("viral_score") or {}).get("total")
    if vs is None or vs >= VIRAL_MIN or sc.get("viral_tuning") or (sc.get("viral_score") or {}).get("critic_ok") is False:
        return
    history, best = [], int(vs)
    for rnd in range(2):
        await setp(3, f"Virality {best}/100 below {VIRAL_MIN}: targeted edit round {rnd + 1}")
        snapshot = _json.loads(_json.dumps(story["script"]))
        try:
            sug, cost = await agents.improvement_pass(story, channel, history)
            await _save_cost(story_id, "llm", cost)
        except Exception as e:
            history.append({"round": rnd + 1, "error": str(e)[:160]})
            break
        changed = _apply_improvements(sug, story["script"]["chunks"])
        if not changed:
            history.append({"round": rnd + 1, "scope": sug.get("scope"), "note": "coach proposed no edits"})
            break
        _, editor = await _editor_pass(story_id, story, channel, set_story)
        await _story_gate(story_id, story, set_story, setp, fix=False)
        new = int((story["script"].get("viral_score") or {}).get("total") or 0)
        ok = new > best and editor.get("factual_ok") is not False and (story["script"].get("flow") or {}).get("ok")
        history.append({"round": rnd + 1, "scope": sug.get("scope"), "scenes": sorted(changed), "before": best,
                        "after": new, "accepted": ok})
        print(f"[pipeline] virality tune {story_id} round {rnd + 1}: {best} → {new} ({'kept' if ok else 'reverted'})", flush=True)
        if ok:
            best = new
            _invalidate_caches(story_id, changed)
            if best >= VIRAL_MIN:
                break
        else:
            story["script"] = snapshot
    story["script"]["viral_tuning"] = {"rounds": history, "final": best, "target": VIRAL_MIN}
    await set_story(script=story["script"])


# ================= improvement coach =================

def _base_score(story):
    total = ((story.get("script") or {}).get("viral_score") or {}).get("total")
    if total is not None:
        return total
    q = story.get("qa") or {}
    return round(q["score"] * 10) if q.get("score") is not None else 0


def _apply_improvements(sug, chunks):
    """Apply the coach's targeted edits to the chunks; returns the set of changed indexes."""
    import difflib
    changed = set()
    for c in (sug.get("edits") or []):
        try:
            idx = int(c.get("index", -1))
        except (TypeError, ValueError):
            continue
        vo = str(c.get("voiceover") or "")
        if vo and any(j != idx and difflib.SequenceMatcher(None, vo, str(o.get("voiceover") or "")).ratio() > 0.8
                      for j, o in enumerate(chunks)):
            continue  # a coach edit must not copy another scene's line
        if 0 <= idx < len(chunks) and isinstance(c, dict):
            for k in ("voiceover", "visual", "video_prompt"):
                if c.get(k):
                    chunks[idx][k] = c[k]
                    changed.add(idx)
    hook_line = sug.get("hook_line") or ""
    if hook_line and chunks:
        chunks[0]["voiceover"] = hook_line
        changed.add(0)
    return changed


def _invalidate_for_settings(story_id, story, opts) -> dict:
    """Drop cached segment clips (and narration, when voice/language changed) rendered with other settings."""
    import shutil

    state = {"clip": render_opts.signature(opts, *render_opts.CLIP_KEYS),
             "voice": render_opts.signature(opts, *render_opts.VOICE_KEYS),
             "visual": render_opts.signature(opts, *render_opts.VISUAL_KEYS)}
    prev = story.get("render_state") or {}
    if prev.get("visual", state["visual"]) != state["visual"] and (prev.get("visual") or opts.get("art_style")):
        # new art style: new character sheet, new stills, new clips (narration is kept)
        shutil.rmtree(MEDIA_ROOT / "frames" / story_id, ignore_errors=True)
        shutil.rmtree(MEDIA_ROOT / "clips" / story_id, ignore_errors=True)
        for f in (MEDIA_ROOT / "char").glob(f"{story_id}*"):
            f.unlink(missing_ok=True)
    if prev.get("voice") and prev["voice"] != state["voice"]:
        shutil.rmtree(MEDIA_ROOT / "audio" / story_id, ignore_errors=True)
        shutil.rmtree(MEDIA_ROOT / "clips" / story_id, ignore_errors=True)
    elif prev.get("clip") and prev["clip"] != state["clip"]:
        shutil.rmtree(MEDIA_ROOT / "clips" / story_id, ignore_errors=True)
    return state


def _invalidate_caches(story_id, changed):
    for i in changed:  # only edited segments re-render
        frame = MEDIA_ROOT / "frames" / story_id / f"{i:02d}.png"
        if frame.exists():  # this scene alone is redrawn (_ai_frame), not its whole 24-scene studio batch
            frame.with_suffix(".redraw").write_text("text changed")
        for sub, ext in (("audio", "mp3"), ("frames", "png")):
            (MEDIA_ROOT / sub / story_id / f"{i:02d}.{ext}").unlink(missing_ok=True)
        (MEDIA_ROOT / "clips" / story_id / f"{i:02d}.mp4").unlink(missing_ok=True)


async def improve_video(story_id: str, setp, job_id=""):
    """Improvement coach: after assessment, pinpoint the weakest scope, apply targeted edits
    (max 2 rounds) and keep them ONLY if the overall viral score improves — auto-revert otherwise."""
    import json as _json

    story = await _load_story(story_id)
    if (story.get("script") or {}).get("owner_locked") or (story.get("script") or {}).get("imported_verbatim"):
        raise RuntimeError("Owner-locked scripts require directed scene edits")
    attempts = story.get("improvements") or []
    if len(attempts) >= 2:
        raise RuntimeError("improvement budget exhausted (2 rounds max)")
    script = story.get("script") or {}
    chunks = script.get("chunks") or []
    if not chunks:
        raise RuntimeError("story has no script")
    base = _base_score(story)
    prev_script = _json.loads(_json.dumps(script))

    channel = await db.channels.find_one({"_id": story["channel_id"]})
    if not channel:
        from bson import ObjectId
        channel = await db.channels.find_one({"_id": ObjectId(story["channel_id"])})

    await set_story_async(story_id, status="rendering", stage="Improvement coach", error="")
    await setp(5, "Pinpointing weakest scope")
    sug, cost = await agents.improvement_pass(story, channel or {}, attempts)
    await _save_cost(story_id, "llm", cost)

    changed = _apply_improvements(sug, chunks)
    _invalidate_caches(story_id, changed)

    story["script"]["chunks"] = chunks
    await db.stories.update_one({"_id": story_id}, {"$set": {
        "script": story["script"], "status": "rendering",
        "stage": f"Improvement round {len(attempts) + 1}: re-render"}})

    await setp(15, "Re-rendering with targeted edits")
    await produce_video(story_id, setp, job_id=job_id)

    fresh = await db.stories.find_one({"_id": story_id})
    new_score = ((fresh.get("script") or {}).get("viral_score") or {}).get("total")
    previous_blocks = set(((story.get("media") or {}).get("quality") or {}).get("blocking") or [])
    current_blocks = set(((fresh.get("media") or {}).get("quality") or {}).get("blocking") or [])
    accepted = current_blocks < previous_blocks or (not current_blocks - previous_blocks and new_score is not None and new_score > base)
    if not accepted:
        await set_story_async(story_id, script=prev_script, stage="Reverting — no score gain")
        # the edited scenes' narration and pictures were made from the REJECTED text: re-made from the restored one
        # (2026-11-13: Vishala's scene 28 kept its rewritten narration after a revert)
        _invalidate_caches(story_id, changed)
        await setp(55, "Reverting to previous script")
        await produce_video(story_id, setp, job_id=job_id)

    iteration = {
        "round": len(attempts) + 1, "scope": sug.get("scope", ""), "why": sug.get("why", ""),
        "base_score": base, "new_score": new_score, "segments_edited": sorted(changed),
        "accepted": accepted, "attempted": True, "at": utcnow().isoformat(),
    }
    await db.stories.update_one(
        {"_id": story_id},
        {"$push": {"improvements": iteration}, "$set": {"updated_at": utcnow()}})
    print(f"[improve] round {iteration['round']}: {base} -> {new_score} "
          f"({'kept' if accepted else 'reverted'}) scope={str(iteration['scope'])[:80]}", flush=True)


# ================= stitch-my-own-media pipeline =================

def _beat_snap(duration: float, mood: str) -> float:
    """Snap a silent slide's duration to a whole number of music beats so cuts land on rhythm."""
    beat = 60.0 / media.MOODS.get(mood, media.MOODS["devotional"])["bpm"]
    return max(beat, round(duration / beat) * beat)


async def _stitch_item(ctx, i, ch, clips, sem, setp, job_id):
    from job_queue import is_cancelled, JobCancelled

    aid = ctx["story_id"]
    channel = ctx["channel"]
    chunks = ctx["chunks"]
    script = ctx["script"]
    async with sem:
        if job_id and is_cancelled(job_id):
            raise JobCancelled()
        src = Path(ch.get("media_path", ""))
        if not src.exists():
            raise RuntimeError(f"uploaded media missing: {src.name}")
        clip = MEDIA_ROOT / "clips" / aid / f"{i:02d}.mp4"
        vo = (ch.get("voiceover") or "").strip()
        aud = None
        if vo:
            aud = MEDIA_ROOT / "audio" / aid / f"{i:02d}.mp3"
            if not _audio_ok(aud):
                await media.synthesize_voice(
                    vo, ctx["opts"]["voice_spec"], channel.get("voice_speed", 1.0), aud,
                    lang_hint=ctx["opts"]["lang"],
                    direction=ch.get("direction") or (channel.get("tone") or "warm storyteller"),
                    expressive=channel.get("expressive_voice", True))
            await _save_cost(aid, "tts", media.tts_cost(vo))
        if ch.get("media_kind") == "video":
            if aud:
                adur = media.ffprobe_duration(aud)
                vdur = ch.get("duration") or max(3.0, adur + 0.6)
                await media.compose_ai_clip(src, aud, await _caption(ctx, i, vo, aud, vdur), clip, vdur,
                                            caption_pos=ctx["opts"]["caption_pos"])
            else:
                await media.stitch_video_clip(
                    src, clip, min(60.0, ch.get("duration") or media.ffprobe_duration(src)))
        else:
            dur = ch.get("duration") or 4.0
            if aud:  # narration always plays in full — extend the slide to fit it
                dur = max(dur, media.ffprobe_duration(aud) + 0.6)
            elif script.get("beat_sync", True):  # silent slides cut on the music's beat
                dur = _beat_snap(dur, channel.get("music_mood") or "devotional")
            cap = await _caption(ctx, i, vo, aud, dur) if vo else None
            await media.make_segment_clip(src, aud, cap, clip,
                                          "zoom_in" if i % 2 == 0 else "zoom_out", dur,
                                          caption_pos=ctx["opts"]["caption_pos"])
        clips.append(clip)
        await setp(10 + int((i + 1) / len(chunks) * 60), f"Item {i + 1}/{len(chunks)}")


async def _stitch_assemble(ctx, clips, setp):
    """Concat → optional music → optional end card → thumbnail. Returns (main, mixed, final)."""
    import shutil

    aid = ctx["story_id"]
    story = ctx["story"]  # was undefined below (pyflakes 2026-10-27; only "stitch"-mode stories reach this path)
    channel = ctx["channel"]
    script = ctx["script"]

    await setp(70, "Stitching")
    await set_story_async(aid, stage="Stitching")
    main = MEDIA_ROOT / "final" / f"{aid}_main.mp4"
    await media.concat_clips(clips, main)
    mixed = main
    if script.get("music", True):
        from services import music
        mixed = MEDIA_ROOT / "final" / f"{aid}_mix.mp4"
        ctx["music_info"] = await music.mix(aid, channel.get("music_mood") or "devotional", ctx["opts"].get("music", "auto"),
                                            main, mixed, min(channel.get("music_volume", 0.12), 0.2))

    final = MEDIA_ROOT / "final" / f"{aid}.mp4"
    if script.get("endcard", True):
        end_clip = await _end_card(channel, aid)
        ending = await _ending_clips(story, channel, ctx["opts"], aid)
        await media.concat_clips([mixed] + ending + [end_clip], final)
    else:
        ending = await _ending_clips(story, channel, ctx["opts"], aid)
        if ending:
            await media.concat_clips([mixed] + ending, final)
        elif mixed != final:
            shutil.copyfile(mixed, final)
    await _watermark(final, channel)

    await setp(85, "Thumbnail & metadata")
    thumb = MEDIA_ROOT / "thumbs" / f"{aid}.jpg"
    await media.run_ffmpeg("ffmpeg", "-y", "-ss", "0.5", "-i", str(final),
                           "-frames:v", "1", "-q:v", "3", str(thumb))
    return main, mixed, final


async def _stitch_metadata(story, channel):
    try:
        meta_, c_ = await agents.make_metadata(story, channel)
        await _save_cost(story["_id"], "llm", c_)
        return meta_ if isinstance(meta_, dict) else {}
    except Exception as e:
        print(f"[pipeline] stitch metadata unavailable: {str(e)[:120]}", flush=True)
        return {"title": story.get("title_english") or story.get("title_hindi", "My video"),
                "description": story.get("moral", ""),
                "hashtags": ["shorts", "story"], "note": "fallback metadata (LLM quota)"}


async def produce_stitch(story_id: str, setp, job_id=""):
    """Stitch user-uploaded images/video clips into one vertical video (optional per-item narration)."""
    from job_queue import is_cancelled, JobCancelled
    from services.ocr import disk_guard

    disk_guard()
    story = await _load_story(story_id)
    channel = await _load_channel(story)
    from services import licensing
    licensing.set_for(channel)  # attribution-free channel: no credited music / sounds
    script = story.get("script") or {}
    chunks = script.get("chunks") or []
    if not chunks:
        raise RuntimeError("no media items to stitch")
    chunks = chunks[:30]

    await set_story_async(story_id, status="rendering", stage="Stitching your media", error="")
    opts = render_opts.resolve(story, channel)
    media.set_canvas(opts["aspect"])
    ctx = {"story_id": story_id, "story": story, "channel": channel, "opts": opts,
           "script": script, "chunks": chunks}
    clips = []
    sem = asyncio.Semaphore(_segment_concurrency())
    await asyncio.gather(*[
        _stitch_item(ctx, i, c, clips, sem, setp, job_id) for i, c in enumerate(chunks)])
    clips.sort()
    if job_id and is_cancelled(job_id):
        raise JobCancelled()

    main, mixed, final = await _stitch_assemble(ctx, clips, setp)
    meta = await _stitch_metadata(story, channel)
    credit = (ctx.get("music_info") or {}).get("attribution")
    if credit and credit not in (meta.get("description") or ""):
        meta["description"] = ((meta.get("description") or "") + "\n\n" + credit).strip()

    await set_story_async(
        story_id, status="in_review", stage="Awaiting review",
        qa={"passed": None, "note": "QA agent skipped — stitched-media videos have no AI script"},
        metadata=meta,
        media={"final": f"/api/media/final/{story_id}.mp4",
               "duration_sec": round(media.ffprobe_duration(final), 1),
               "aspect": opts["aspect"],
               "thumbnail": f"/api/media/thumbs/{story_id}.jpg"})

    for inter in (main, mixed if mixed != main else None):  # intermediates are rebuildable
        if inter:
            Path(inter).unlink(missing_ok=True)
    for ch in chunks:  # free the uploaded originals once the final render exists
        Path(ch.get("media_path", "")).unlink(missing_ok=True)
