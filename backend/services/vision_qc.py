"""Character-consistency QC with a local vision model (Ollama qwen3-vl).

Two stages, because a vision model that is told who should be in a picture tends to "see" them (the 30B model passed
Shiva-with-a-trunk as "Lord Shiva, matches"):
  1. DESCRIBE — literal, name-free description of every figure (head type, face, skin, hair, costume, held items).
  2. JUDGE    — the same model, text only, maps those descriptions to the character bible and lists contradictions.

frame_check(): scene still vs. the bible.         clip_check(): later clip frames vs. the approved still.
motion():      motion prompt written from the still (only what is visible; confident, fluid motion).

Placement: the studio's director step aborts when ANY Ollama model sits in VRAM ("Ollama CPU placement required",
studio_story_batch_v012/director_edit.py), and the CPU is shared with other heavy LLM work (one image can take >10 min).
So a call uses the A2 only under StoryForge's studio lock (no StoryForge image batch / director step can start), with no
studio queue job running and >= 7.5 GB VRAM free, and the model is unloaded right after (keep_alive 0). Otherwise CPU.
VISION_QC_GPU=false forces the CPU.
The verdicts are advisory evidence for a gate with bounded regenerations; a human reviewer can accept a flagged frame.
"""
import asyncio
import base64
import hashlib
import io
import json
import re
import os
from pathlib import Path

import httpx

MODEL = os.environ.get("VISION_QC_MODEL", "qwen3-vl:8b-instruct")
TIMEOUT = float(os.environ.get("VISION_QC_TIMEOUT_SECONDS", "900"))
RULES_VERSION = "r4"  # r3 (2026-10-28): group characters never count as duplicated. deterministic rules only (group/animal/public-setting aware since 2026-10-21): re-judges cached descriptions
VERSION = "v9"  # v9 (2026-10-24): duplicate-copy check in crowd scenes (DINOv2). v8 (2026-10-22): ≤6 described figures + background group (crowded scenes overflowed the reply)  # v7 (2026-10-21): per-scene figure count + arms rule. Bump to invalidate cached verdicts when the prompts change


def enabled() -> bool:
    from services import llm
    return bool(llm.ollama_url()) and os.environ.get("VISION_QC", "true").strip().lower() in ("1", "true", "yes")


async def _gpu_free() -> bool:
    """Call only while holding studio_local._GLOBAL."""
    if os.environ.get("VISION_QC_GPU", "true").strip().lower() not in ("1", "true", "yes"):
        return False
    try:
        import subprocess
        from services import studio_video
        if studio_video._any_queue_job_running():
            return False
        # an IDLE ComfyUI left resident by image batches holds ~12 GB: release it like clip jobs do, rather than
        # falling back to the CPU (a CPU vision call took 46 of 64 cores for 10+ minutes, 2026-10-20)
        async def _quiet(_text):
            return None
        await studio_video._release_comfy(_quiet)
        import asyncio
        for _ in range(8):  # our previous call may still be unloading (keep_alive 0 is asynchronous): give it ~15 s
            free = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                  capture_output=True, text=True, timeout=10).stdout.split()
            if bool(free) and int(free[0]) >= 7500:
                return True
            await asyncio.sleep(2)
        # our own model still resident from the previous call (unload is asynchronous): reuse it
        from services import llm
        ps = httpx.get(f"{vision_url()}/api/ps", timeout=10).json().get("models", [])
        return any(m.get("name") == MODEL and (m.get("size_vram") or 0) > 0 for m in ps)
    except Exception:
        return False


def vision_url() -> str:
    """StoryForge's own GPU Ollama (storyforge-ollama-gpu.service, :11442) — vision QC queued for minutes behind CPU
    text generation on the shared :11434 and timed out as "QC unavailable" (7 scenes, 2026-10-22)."""
    from services import llm
    return (os.environ.get("VISION_OLLAMA_URL") or llm.ollama_url()).rstrip("/")


def _jpeg(path: Path, size: int = 896) -> str:
    from PIL import Image
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((size, size))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()


async def _ask(images: list, system: str, prompt: str, schema: dict, max_tokens: int = 700) -> dict:
    """One vision call; a reply cut off by the token cap (invalid JSON) is retried once with double the cap instead of
    failing the QC open (E2E 2026-10-20: scene 10's check was skipped on a truncated description)."""
    try:
        return await _ask_once(images, system, prompt, schema, max_tokens)
    except json.JSONDecodeError:
        return await _ask_once(images, system, prompt, schema, max_tokens * 2)


async def _ask_once(images: list, system: str, prompt: str, schema: dict, max_tokens: int) -> dict:
    from services import studio_local
    # wait a little for the GPU instead of dropping to the CPU at once: an 8B vision call takes seconds on the A2 and
    # minutes on the CPU; when the lock was momentarily held by a text call, render QC and scripts both ended up on
    # the CPU beside an idle GPU (2026-10-22). A long holder (a clip, a stills batch) still sends QC to the CPU.
    try:
        await asyncio.wait_for(studio_local._GLOBAL.acquire(), timeout=float(os.environ.get("VISION_QC_GPU_WAIT_S", "120")))
    except asyncio.TimeoutError:
        return await _call(images, system, prompt, schema, max_tokens, gpu=False)
    try:  # no StoryForge studio job (and its CPU-placement check) can start meanwhile
        if await _gpu_free():
            return await _call(images, system, prompt, schema, max_tokens, gpu=True)
    finally:
        studio_local._GLOBAL.release()
    return await _call(images, system, prompt, schema, max_tokens, gpu=False)


async def release_gpu():
    """Unload every model on StoryForge's GPU Ollama now (vision QC and the creative text models) — before a studio
    job, whose ComfyUI needs the whole card."""
    try:
        async with httpx.AsyncClient(timeout=60) as c:
            ps = (await c.get(f"{vision_url()}/api/ps")).json().get("models", [])
            for m in ps or [{"name": MODEL}]:
                await c.post(f"{vision_url()}/api/generate", json={"model": m.get("name"), "keep_alive": 0})
    except Exception:
        pass


async def _call(images: list, system: str, prompt: str, schema: dict, max_tokens: int, gpu: bool) -> dict:
    from services import llm
    if gpu:
        # Ollama reuses an already-loaded copy whatever num_gpu says: evict a CPU-resident copy first
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                ps = (await c.get(f"{vision_url()}/api/ps")).json().get("models", [])
            if any(m.get("name") == MODEL and not m.get("size_vram") for m in ps):
                await release_gpu()
        except Exception:
            pass
    # keep_alive 0 either way: a lingering CPU copy would pin later GPU calls to the CPU, and a lingering GPU copy
    # would block the studio's director step
    body = {"model": MODEL, "stream": False, "format": schema, "keep_alive": 0,
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": max_tokens, "num_gpu": 99 if gpu else 0,
                        # CPU fallback stays polite: memory-bound inference gains little beyond ~12 threads
                        **({} if gpu else {"num_thread": int(os.environ.get("VISION_QC_CPU_THREADS", "12"))})},
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": prompt, **({"images": [_jpeg(Path(p)) for p in images]} if images else {})}]}
    async with httpx.AsyncClient(timeout=TIMEOUT) as c:
        r = await c.post(f"{vision_url()}/api/chat", json=body)
        r.raise_for_status()
        return json.loads(r.json()["message"]["content"])


def bible(story: dict) -> str:
    chars = story.get("characters") or []
    if chars:
        return "\n".join(f"- {c.get('name') or c.get('id')}: {str(c.get('description') or '')[:500]}" for c in chars)
    return str((story.get("character_sheet") or {}).get("anchor") or "")[:2500]


def _key(*parts) -> str:
    h = hashlib.sha1(VERSION.encode())
    for p in parts:
        h.update(p if isinstance(p, bytes) else str(p).encode())
    return h.hexdigest()


# ---------- 1. describe (name-free) ----------
_FIELDS = ["position", "head", "face", "skin", "hair", "costume", "arms", "holding_or_riding"]
DESCRIBE_SCHEMA = {"type": "object", "required": ["figures"], "properties": {"figures": {"type": "array", "items": {
    "type": "object", "required": _FIELDS, "properties": {k: {"type": "string"} for k in _FIELDS}}}}}
DESCRIBE_SYSTEM = ("You describe images precisely and literally, like a police sketch artist. You never guess who a figure "
                   "is; you only describe what is drawn.")
DESCRIBE_PROMPT = ("Describe the human or human-bodied figures in this image, left to right, including partly visible ones "
                   "— at most the 6 most prominent; if there are more, add ONE final entry with position \"background group\" "
                   "summarising the rest in a few words. Keep every field short. "
                   "For each: position; HEAD (exactly what kind of head: human head, elephant head with trunk, animal head, "
                   "more than one head, etc.); face; skin colour; hair; costume; ARMS (how many arms are drawn, as a number); "
                   "what each hand holds, and what it rides. Be literal.")


async def describe(image: Path) -> list:
    figs = (await _ask([image], DESCRIBE_SYSTEM, DESCRIBE_PROMPT, DESCRIBE_SCHEMA, max_tokens=1600)).get("figures") or []
    # the summarised background group is not a figure for the counting rules
    return [f for f in figs if "background group" not in str(f.get("position") or "").lower()]


# ---------- 2. judge (text only) ----------
JUDGE_SYSTEM = ("You are the continuity supervisor of an illustrated story video. You compare literal descriptions of the "
                "figures in a picture with the CHARACTER BIBLE and report only real identity errors. Art style, lighting, "
                "poses and minor costume details are not errors.")
JUDGE_SCHEMA = {"type": "object", "required": ["mapping", "issues"], "properties": {
    "mapping": {"type": "array", "items": {"type": "object", "required": ["figure", "character", "consistent"], "properties": {
        "figure": {"type": "string"}, "character": {"type": "string"}, "consistent": {"type": "boolean"}}}},
    "issues": {"type": "array", "items": {"type": "string"}}}}


def _figures_text(figs: list) -> str:
    return "\n".join(f"{n + 1}. " + "; ".join(f"{k}: {f.get(k, '')}" for k in _FIELDS) for n, f in enumerate(figs)) or "(no figures)"


async def _attribute_check(story, chunk, frame):
    """Verify visible, character-specific anatomy where the head-type rule cannot identify the subject."""
    from services import cast_design, gemini_text, life_stages, scene_direction
    from tools import paid_repair
    targets = []
    refs = []
    for c in scene_direction.cast_chars(story, chunk):
        age = cast_design.age(c)
        age = age if age is not None else life_stages.implied_age(c)
        if age >= 13 and scene_direction.arms_of(c) <= 2:
            continue
        targets.append(str(c.get("name")) + ": " + str(c.get("description")))
        ref = (story.get("library_refs") or {}).get(c.get("id"))
        if ref and Path(ref).is_file() and len(refs) < 3:
            refs.append(Path(ref))
    if not targets:
        return [], []
    prompt = ("Inspect the FIRST image, scene still. Remaining images establish identity only. Pose, framing, objects and costume in a reference portrait are not scene requirements. The written life stage takes precedence; a child must have no adult facial hair. "
              "Check visible facial hair on each child, life stage, extra/missing arms and prescribed objects "
              "in each visible hand. Attribute findings to the correct figure. Cropped or occluded details are "
              "unknown. List only clearly visible contradictions. Return JSON with issues (list of strings). "
              + " ".join(targets))
    try:
        parts = [paid_repair._part(p, 768) for p in [frame, *refs]]
        verdict = await gemini_text._json_call_once("visual_qc", "Review character anatomy.", prompt, 0, parts)
        issues = verdict.get("issues") if isinstance(verdict, dict) else None
        if isinstance(issues, list) and all(isinstance(item, str) for item in issues):
            return issues[:4], []
    except (RuntimeError, httpx.HTTPError):
        pass
    return [], ["Focused character check unavailable; verify age, facial hair, visible arms and held objects."]


async def frame_check(story: dict, chunk: dict, frame: Path) -> dict:
    """{"ok", "issues", "figures", "mapping"} for a scene still. Descriptions are cached in <frame>.figs.json (by image),
    verdicts in <frame>.qc.json (by descriptions + bible + scene cast + prompt version)."""
    frame = Path(frame)
    img_key = hashlib.sha1(frame.read_bytes()).hexdigest()
    figs_side = Path(f"{frame}.figs.json")
    try:
        cached = json.loads(figs_side.read_text())
        figs = cached["figures"] if cached.get("key") == img_key and cached.get("version") == VERSION else None
    except (OSError, ValueError, KeyError):
        figs = None
    if figs is None:
        figs = await describe(frame)
        figs_side.write_text(json.dumps({"key": img_key, "version": VERSION, "figures": figs}, ensure_ascii=False))
    cast = _cast_names(story, chunk)
    refs = story.get("library_refs") or {}
    ref_hashes = [hashlib.sha256(Path(refs[cid]).read_bytes()).hexdigest() for cid in chunk.get("cast") or []
                  if refs.get(cid) and Path(refs[cid]).is_file()]
    k = _key(img_key, json.dumps(figs, sort_keys=True), bible(story), cast, RULES_VERSION, str(ref_hashes),
             json.dumps(chunk.get("video_prompt") or "", ensure_ascii=False),
             # the verdict depends on whether extras are allowed: a description repair (crowd) must not hit a stale "fail"
             str(bool(chunk.get("crowd"))), str(chunk.get("image_prompt") or ""))
    side = Path(f"{frame}.qc.json")
    try:
        cached = json.loads(side.read_text())
        if cached.get("key") == k:
            return cached["result"]
    except (OSError, ValueError, KeyError):
        pass
    prompt = (f"CHARACTER BIBLE:\n{bible(story)}\n\nCHARACTERS THIS SCENE IS MEANT TO SHOW (a hint, may be incomplete): {cast or 'not given'}\n\n"
              f"FIGURES IN THE PICTURE (literal descriptions):\n{_figures_text(figs)}\n\n"
              "Step 1 - for each figure pick the bible character it fits BEST overall: head type first (human head vs "
              "elephant head), then costume colours, animal/mount beside it, hair, and held items (several characters may "
              "carry similar weapons, so never decide on a weapon alone). Use 'unknown' only if nothing fits.\n"
              "Step 2 - report an issue ONLY for: (a) a figure whose head or face belongs to a different character than its "
              "costume/role (e.g. an elephant head with trunk on a figure dressed and placed as a character whose bible "
              "face is human); (b) the same character appearing twice (e.g. two elephant-headed figures when the bible has "
              "one elephant-headed character); (c) a figure that fits no bible character and is not plausibly a background "
              "extra. Name the figure's position and say what is wrong. Leave issues empty when every figure fits.")
    out = await _ask([], JUDGE_SYSTEM, prompt, JUDGE_SCHEMA, max_tokens=700)
    advisory = [str(i).strip() for i in (out.get("issues") or []) if str(i).strip()]
    counts = await head_counts(frame, _count_kinds(story))
    issues = list(dict.fromkeys(head_rule_issues(story, figs) + count_rule_issues(story, counts)
                                + scene_rule_issues(story, chunk, figs, counts)))
    from services import scene_direction as _sd
    if not issues and _sd.allows_extras(chunk, story) and _sd.cast_chars(story, chunk):
        # crowd scenes switch the figure count off, and a second copy of a cast member hid among the extras (a second
        # Krishna in the city gate, a crownless second Indra on the battlefield — bench 2026-10-24)
        issues += await duplicate_issues(story, chunk, frame)
    extra, deferred = await _attribute_check(story, chunk, frame)
    issues.extend(extra)
    result = {"ok": not issues, "issues": issues, "advisory": deferred + advisory[:4], "figures": figs, "counts": counts,
              "mapping": out.get("mapping") or []}
    side.write_text(json.dumps({"key": k, "result": result}, ensure_ascii=False))
    return result


# ---------- deterministic identity rules (the hard gate) ----------
# The literal descriptions are reliable about head type; LLM judgements over them are not (they both missed
# Shiva-with-a-trunk and flagged correct frames). So the gate is a count rule on head types; LLM findings are advisory.
HEAD_TYPES = {"elephant": ("elephant", "trunk", "gaja"), "monkey": ("monkey", "vanara", "ape"), "lion": ("lion",),
              "bird": ("bird", "eagle", "garuda", "beak"), "horse": ("horse",), "bull": ("bull", "nandi")}


def head_type(text: str) -> str:
    t = (text or "").lower()
    for kind, words in HEAD_TYPES.items():
        if any(w in t for w in words):
            return kind
    return "human"


# animals who are characters themselves (2026-11-12: Airavata, "male, 50 (elephant years), four tusks", counted as
# human-headed → every scene with him failed "elephant head, bible has 0" and no redraw could pass)
ANIMAL_NAMES = {"airavata": "elephant", "airavat": "elephant", "jatayu": "bird", "sampati": "bird",
                "uchchaihshravas": "horse", "uchchaishravas": "horse", "nandi": "bull", "garuda": "bird"}


_OBJECT_AFTER = (r"\s*(?:crest|buckle|emblem|motif|ornament|helmet|armlet|clasp|handle|hilt|staff|ring|shield|banner|"
                 r"belt|brooch|pendant|carving|carvings|engraving|insignia|mace|throne|seal|amulet|earring|earrings|"
                 r"pattern|design|crown|necklace|medallion|standard|flag|sceptre|scepter)")


def character_head(c: dict) -> str:
    """Head type a bible character is described with ("elephant head", "curved trunk", ... else human), or the animal
    the character IS: a known divine animal (Airavata, Garuda, Nandi …), a name ending in an animal word ("The Lion",
    "Ashvamedha horse" — not "Hemu (Horse)" or "horse_trader"), or "(elephant years)". An ornament ("a lion-head
    crest", "lion-face buckle") is not the character's head (Hemu was counted as lion-headed for his helmet crest)."""
    desc = str(c.get("description") or "").lower()
    for k, ws in HEAD_TYPES.items():
        for w in ws:
            if w == "trunk":
                if re.search(r"\btrunk\b", desc) and not re.search(r"\btrunks?\s+of\b|\btree trunk", desc):
                    return k
                continue
            for m in re.finditer(rf"\b{w}[ -](?:head|face)(?:ed)?", desc):
                if not re.match(_OBJECT_AFTER, desc[m.end():]):
                    return k
    name = re.sub(r"\(.*?\)", " ", str(c.get("name") or "")).lower()
    words = re.findall(r"[a-z]+", name)
    for w in words + re.findall(r"[a-z]+", str(c.get("id") or "").lower()):
        if w in ANIMAL_NAMES:
            return ANIMAL_NAMES[w]
    for k, ws in HEAD_TYPES.items():
        if (words and words[-1] in ws and words[-1] not in ("trunk", "beak")) or any(f"({w} years)" in desc for w in ws):
            return k
    return "human"


def bible_head_counts(story: dict) -> dict:
    """How many bible characters have each head type."""
    counts = {}
    for c in story.get("characters") or []:
        kind = character_head(c)
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def head_rule_issues(story: dict, figs: list) -> list:
    allowed = bible_head_counts(story)
    seen = {}
    for f in figs:
        kind = head_type(f.get("head"))
        if kind != "human":
            seen[kind] = seen.get(kind, 0) + 1
    out = []
    for kind, n in seen.items():
        if n > allowed.get(kind, 0):
            who = [c.get("name") for c in story.get("characters") or [] if character_head(c) == kind]
            out.append(f"{n} figure(s) with a {kind} head, but the character bible has {allowed.get(kind, 0)}"
                       + (f" ({', '.join(who)})" if who else "") + " — a character got another character's head")
    return out


# Targeted counting is the second hard signal: a free description once labelled Shiva-with-a-trunk "human head",
# while "count every face with a trunk" got all 7 calibration images right (2026-10-20).
HEAD_COUNT_ASK = {"elephant": "an elephant head OR an elephant trunk hanging from the face (even if the rest of the face looks human)",
                  "monkey": "a monkey or ape face", "lion": "a lion head or lion face", "bird": "a bird head or a beak",
                  "horse": "a horse head", "bull": "a bull head or bull horns"}
COUNT_SYSTEM = "You count things in images precisely. Look at every face closely, including small and background figures."


async def head_counts(image: Path, kinds: list) -> dict:
    props = {k: {"type": "integer"} for k in kinds}
    schema = {"type": "object", "required": [*kinds, "total_figures"], "properties": {**props, "total_figures": {"type": "integer"}}}
    asks = "; ".join(f"'{k}': figures with {HEAD_COUNT_ASK[k]}" for k in kinds)
    out = await _ask([image], COUNT_SYSTEM,
                     f"Look closely at the FACE of every human-bodied figure, including tall figures in the background. Count: {asks}. "
                     "Then count all human-bodied figures as total_figures.", schema, max_tokens=150)
    return {k: int(out.get(k) or 0) for k in [*kinds, "total_figures"]}


def count_rule_issues(story: dict, counts: dict) -> list:
    allowed = bible_head_counts(story)
    return [f"{n} figure(s) with a {k} head or {k} features, but the character bible has {allowed.get(k, 0)} "
            f"— a character got another character's head" for k, n in counts.items()
            if k != "total_figures" and n > allowed.get(k, 0)]


def _arm_count(text) -> int:
    """'4', 'four', 'four arms (two raised)' -> 4; 0 when unknown."""
    import re as _re
    t = str(text or "").lower()
    m = _re.search(r"\d+", t)
    if m:
        return int(m.group())
    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "eight": 8, "ten": 10, "twenty": 20}
    hit = next((w for w in words if _re.search(rf"\b{w}\b", t)), None)
    return words[hit] if hit else 0


def scene_rule_issues(story: dict, chunk: dict, figs: list, counts: dict) -> list:
    """Per-SCENE rules (review 2026-10-21: an extra Parvati and an extra giant figure passed because the rules only
    compared animal heads with the whole story's bible): figure total vs the scene's cast, head types vs the cast, and
    the bible's number of arms for characters identifiable by a unique head type."""
    from services import scene_direction
    chars = scene_direction.cast_chars(story, chunk)
    if not chars:
        return []
    out = []
    n_desc = len(figs)
    n_count = counts.get("total_figures") if isinstance(counts.get("total_figures"), int) else n_desc
    humans = [c for c in chars if not scene_direction.is_animal(c)]   # figures are human-bodied; animals do not count
    if not scene_direction.allows_extras(chunk, story) and min(n_desc, n_count) > len(humans):
        out.append(f"{min(n_desc, n_count)} figures, but this scene's cast is {len(humans)} "
                   f"({', '.join(c.get('name') for c in humans) or 'no person'}) — an extra or duplicated character appeared")
    want = {}
    for c in chars:
        want[character_head(c)] = want.get(character_head(c), 0) + 1
    for kind in {head_type(f.get("head")) for f in figs} - {"human"}:
        got = sum(1 for f in figs if head_type(f.get("head")) == kind)
        if got > want.get(kind, 0):
            out.append(f"{got} figure(s) with a {kind} head but this scene's cast has {want.get(kind, 0)}")
    for c in chars:
        need, kind = scene_direction.arms_of(c), character_head(c)
        same = [f for f in figs if head_type(f.get("head")) == kind]
        if need and kind != "human" and len(same) == 1:
            got = _arm_count(same[0].get("arms"))
            if got and got < need:
                out.append(f"{c.get('name')} is drawn with {got} arms; the character bible says {need}")
    return out


def _count_kinds(story: dict) -> list:
    """Animal head types to count: those in the bible, plus elephant as the commonest leak in Indian mythology art."""
    return sorted({k for k in bible_head_counts(story) if k != "human"} | {"elephant"})


def _cast_names(story: dict, chunk: dict) -> str:
    names = {c.get("id"): c.get("name") or c.get("id") for c in story.get("characters") or []}
    return ", ".join(names.get(c, c) for c in (chunk.get("cast") or []) if c)


CLIP_SCHEMA = {"type": "object", "required": ["issues"], "properties": {"issues": {"type": "array", "items": {"type": "string"}}}}


async def clip_check(story: dict, still: Path, frames: list) -> dict:
    """Later frames of a clip vs. its approved still: same figures with the same heads/faces, nobody new or merged."""
    ref = await describe(still)
    later = [await describe(f) for f in frames]
    listing = "\n\n".join(f"LATER FRAME {n + 1}:\n{_figures_text(f)}" for n, f in enumerate(later))
    prompt = (f"CHARACTER BIBLE:\n{bible(story)}\n\nFIRST FRAME (approved):\n{_figures_text(ref)}\n\n{listing}\n\n"
              "Compare each later frame with the first frame. Issues: a figure that is not in the first frame appears; "
              "a figure's head type, face or skin changes (e.g. a human head becomes an elephant head); two figures merge; "
              "a figure is duplicated. Ignore changes in pose, position, camera framing and lighting, and ignore a figure "
              "that is simply cropped by the frame edge. Empty issues when the figures stay the same.")
    out = await _ask([], JUDGE_SYSTEM, prompt, CLIP_SCHEMA, max_tokens=400)
    advisory = [str(i).strip() for i in (out.get("issues") or []) if str(i).strip()]
    # hard rules: nobody new (allow one miscount), no head-type change (e.g. a human head becoming a trunk)
    issues = []
    ref_heads = [head_type(f.get("head")) for f in ref]
    for n, figs in enumerate(later, 1):
        heads = [head_type(f.get("head")) for f in figs]
        if len(figs) > len(ref) + 1:
            issues.append(f"frame {n}: {len(figs)} figures, the approved frame has {len(ref)} — someone new appeared")
        for kind in set(heads) - {"human"}:
            if heads.count(kind) > ref_heads.count(kind):
                issues.append(f"frame {n}: {heads.count(kind)} {kind}-headed figure(s), the approved frame has "
                              f"{ref_heads.count(kind)} — a head changed")
        issues += head_rule_issues(story, figs)
    for n, f in enumerate(frames, 1):
        issues += [f"frame {n}: {i}" for i in count_rule_issues(story, await head_counts(f, _count_kinds(story)))]
    return {"ok": not issues, "issues": list(dict.fromkeys(issues))[:6], "advisory": advisory[:4], "first": ref, "later": later}


# ---------- motion prompts ----------
MOTION_SYSTEM = (
    "You direct motion for an image-to-video model. The image is the exact first frame. Write one vivid motion prompt for "
    "a 5 second shot. The main visible character performs ONE clear, full-range action at real-life speed and completes "
    "it within the shot (e.g. turns fully toward another character and raises a hand while speaking, lifts and plants a "
    "spear, bows deeply, steps forward, laughs; an animal spreads its wings wide or swings its head round), plus lively "
    "secondary motion (breathing, blinking, hair and cloth swaying in a breeze, flickering light). Do NOT use the words "
    "slowly, gently, subtle, slightly or barely; motion must be clearly visible, smooth and physically realistic. "
    "Use only people, animals and things VISIBLE in the image; never mention anyone not visible, even if the scene text "
    "names them. 2-3 sentences, English.")
MOTION_SCHEMA = {"type": "object", "required": ["visible", "motion"], "properties": {
    "visible": {"type": "array", "items": {"type": "string"}}, "motion": {"type": "string"}}}


async def motion(scene: str, frame: Path, line: str = "", part: str = "") -> dict:
    """`line` = the narration spoken during this shot: the action must show what it says, so picture and voice agree.
    `part` = e.g. "part 2 of 2": the image is the last frame of the previous part — continue that action naturally."""
    sync = (f"\nNarration spoken DURING this shot (any language): \"{line}\" — the main action must visibly act out "
            f"what this line describes (who does what), as far as the visible characters allow." if line else "")
    cont = (f"\nThis is {part} of one continuous scene: the image is the last frame of the previous part; continue the "
            f"movement from exactly this pose, no reset." if part else "")
    return await _ask([frame], MOTION_SYSTEM, f"Scene text: {scene}{sync}{cont}\nList what is visible, then the motion prompt.",
                      MOTION_SCHEMA, max_tokens=400)


# ---------- repair support: who got the wrong head, and where ----------
LOCATE_SCHEMA = {"type": "object", "required": ["character", "head_box", "reason"], "properties": {
    "character": {"type": "string"}, "head_box": {"type": "array", "items": {"type": "integer"}}, "reason": {"type": "string"}}}


def identity_anchor(story: dict, c: dict) -> str:
    """Contrasting identity text: who has a human face and who has which animal head."""
    kind = character_head(c)
    others = {character_head(o) for o in story.get("characters") or [] if o is not c} - {"human"}
    if kind == "human":
        bad = ", ".join(sorted(others | {"elephant"}))
        return (f"{c.get('name')} has a HUMAN face and head (human nose, eyes, mouth and ears) — absolutely no trunk, "
                f"no tusks, no {bad} features")
    return f"{c.get('name')} has a {kind} head (the only {kind}-headed figure)"


async def locate_impugned(story: dict, frame: Path, counts: dict) -> dict:
    """Which bible character carries a head it should not have, and that head's box (0-1000). {} when unsure."""
    allowed = bible_head_counts(story)
    kinds = [k for k, n in counts.items() if k != "total_figures" and n > allowed.get(k, 0)]
    if not kinds:
        return {}
    chars = story.get("characters") or []
    human = [c for c in chars if character_head(c) == "human"]
    animal = [c for c in chars if character_head(c) != "human"]
    listing = ("CHARACTERS WITH HUMAN FACES:\n" + "\n".join(f"- {c.get('id')}: {str(c.get('description', ''))[:260]}" for c in human)
               + "\nANIMAL-HEADED CHARACTERS:\n" + "\n".join(f"- {c.get('id')} ({character_head(c)} head): "
                                                           f"{str(c.get('description', ''))[:200]}" for c in animal))
    prompt = (f"{listing}\n\nIn this image a figure that should have a human face has a {' or '.join(kinds)} head or features. "
              "Identify which human-faced character it is dressed as (judge by costume, size, hair, headwear, ornaments, "
              "weapons, companions — NOT by the head) and give the bounding box of THAT figure's head as [x1, y1, x2, y2] "
              "in 0-1000 normalized coordinates. character must be one of the human-faced ids above.")
    out = await _ask([frame], "You locate things in images precisely.", prompt, LOCATE_SCHEMA, max_tokens=200)
    cid = str(out.get("character") or "").strip().lower()
    box = out.get("head_box") or []
    match = next((c for c in human if str(c.get("id", "")).lower() == cid or str(c.get("name", "")).lower() == cid), None)
    if not match or len(box) != 4 or not (0 <= box[0] < box[2] <= 1000 and 0 <= box[1] < box[3] <= 1000):
        return {}
    return {"character": match, "box": box, "kinds": kinds, "reason": out.get("reason", "")}


# bounded: on a crowd scene an open list ran past the token cap and the half-written JSON crashed the repair (2026-10-24)
EXTRA_SCHEMA = {"type": "object", "required": ["figures"], "properties": {"figures": {"type": "array", "maxItems": 8, "items": {
    "type": "object", "required": ["who", "pose", "box"], "properties": {
        "who": {"type": "string", "maxLength": 40}, "pose": {"type": "string", "maxLength": 20},
        "box": {"type": "array", "minItems": 4, "maxItems": 4, "items": {"type": "integer"}}}}}}}
POSES = ("kneel", "bow", "sit", "lie", "lying", "walk", "run", "fight", "meditat", "pray", "stand", "fly", "ride", "dance", "sleep")


async def figure_boxes(story: dict, chunk: dict, frame: Path) -> list:
    """Every person in the still: {who, pose, box [x1,y1,x2,y2] 0-1000} (the vision model describes, code decides)."""
    from services import scene_direction
    cast = scene_direction.cast_chars(story, chunk)
    listing = "\n".join(f"- {c.get('name')}: {scene_direction.signature(c, 140)}" for c in cast) or "- (none)"
    prompt = (f"Characters that may appear:\n{listing}\n\nList EVERY person in this picture, background ones included. For each "
              "give: who — the matching name from the list, or 'unknown'; pose — one word (standing, kneeling, bowing, sitting, "
              "lying, walking, fighting, meditating, flying, other); box — the whole body head to feet as [x1, y1, x2, y2] in "
              "0-1000 normalized coordinates. A character drawn twice is listed twice. At most 8 people, the largest "
              "first (a crowd in the background is not listed person by person).")
    try:
        out = await _ask([frame], "You locate and describe people in images precisely.", prompt, EXTRA_SCHEMA, max_tokens=700)
    except ValueError as e:  # an unreadable reply means "no boxes", never a crashed repair
        print(f"[vision_qc] figure boxes unreadable ({str(e)[:100]})", flush=True)
        return []
    return [f for f in out.get("figures") or [] if isinstance(f, dict) and len(f.get("box") or []) == 4
            and 0 <= f["box"][0] < f["box"][2] <= 1000 and 0 <= f["box"][1] < f["box"][3] <= 1000]


def cast_similarity(story: dict, chunk: dict, frame: Path, figs: list) -> dict:
    """{cast id: [DINOv2 similarity of each figure crop to that character's portrait]}."""
    import tempfile
    from PIL import Image
    from services import likeness, scene_direction, studio_repair
    cast = scene_direction.cast_chars(story, chunk)
    ports = {c.get("id"): studio_repair.portrait(story.get("_id", ""), c.get("id"), story) for c in cast}
    ports = {k: v for k, v in ports.items() if v}
    if not ports or not figs:
        return {}
    im = Image.open(frame).convert("RGB")
    W, H = im.size
    vecs = []
    with tempfile.TemporaryDirectory() as td:
        for n, f in enumerate(figs):
            x1, y1, x2, y2 = [int(v) for v in f["box"]]
            crop = im.crop((x1 * W // 1000, y1 * H // 1000, max(x1 * W // 1000 + 8, x2 * W // 1000),
                            max(y1 * H // 1000 + 8, y2 * H // 1000)))
            cp = Path(td) / f"f{n}.png"
            crop.save(cp)
            vecs.append(likeness.embed(cp))
    return {cid: [round(float(v @ likeness.embed(pp)), 3) for v in vecs] for cid, pp in ports.items()}


DUP_SIM = float(os.environ.get("DUP_LIKENESS_MIN", "0.55"))


def assign_copies(sims: dict) -> dict:
    """{cast id: [figure indexes]} — a figure is a copy of X when X is its best-matching cast portrait and the DINOv2
    similarity is >= DUP_SIM. Calibrated on 12 bench stills: 3/3 duplicated scenes caught (two Krishnas 0.63/0.61 and
    0.67/0.67, a second Indra 0.61), 0 false alarms on 9 clean ones incl. crowds; best-match keeps Muchukunda (0.68 to
    himself, 0.65 to Indra) from counting as a second Indra."""
    out = {}
    ids = list(sims)
    n = len(next(iter(sims.values()))) if sims else 0
    for f in range(n):
        best = max(ids, key=lambda c: sims[c][f])
        if sims[best][f] >= DUP_SIM:
            out.setdefault(best, []).append(f)
    return out


async def duplicate_issues(story: dict, chunk: dict, frame: Path) -> list:
    try:
        figs = await figure_boxes(story, chunk, frame)
        copies = assign_copies(cast_similarity(story, chunk, frame, figs))
    except Exception as e:
        print(f"[vision_qc] duplicate check unavailable ({type(e).__name__}: {str(e)[:100]})", flush=True)
        return []
    from services.cast_design import is_group
    names = {c.get("id"): c.get("name") for c in story.get("characters") or []}
    groups = {c.get("id") for c in story.get("characters") or [] if isinstance(c, dict) and is_group(c)}
    # a group is many people by design: "Manipura soldiers appears 3 times" failed scenes 7 and 8 of Arjuna (2026-10-28)
    return [f"{names.get(cid, cid)} appears {len(ix)} times — a duplicated character appeared" for cid, ix in copies.items()
            if len(ix) > 1 and cid not in groups]


def _protect_cast(story: dict, chunk: dict, frame: Path, figs: list) -> set:
    """ids of the figures that are the best DINOv2 match for each cast member's portrait (never removed)."""
    import tempfile
    from PIL import Image
    from services import likeness, scene_direction, studio_repair
    out = set()
    try:
        cast = scene_direction.cast_chars(story, chunk)
        ports = {c.get("id"): studio_repair.portrait(story.get("_id", ""), c.get("id"), story) for c in cast}
        ports = {k: v for k, v in ports.items() if v}
        if not ports or not figs:
            return out
        im = Image.open(frame).convert("RGB")
        W, H = im.size
        vecs = []
        with tempfile.TemporaryDirectory() as td:
            for n, f in enumerate(figs):
                x1, y1, x2, y2 = [int(v) for v in f["box"]]
                crop = im.crop((x1 * W // 1000, y1 * H // 1000, max(x1 * W // 1000 + 8, x2 * W // 1000),
                                max(y1 * H // 1000 + 8, y2 * H // 1000)))
                cp = Path(td) / f"f{n}.png"
                crop.save(cp)
                vecs.append(likeness.embed(cp))
            for cid, pp in ports.items():
                pv = likeness.embed(pp)
                sims = [float(v @ pv) for v in vecs]
                best = max(range(len(sims)), key=lambda k: sims[k])
                out.add(id(figs[best]))
                print(f"[vision_qc] {cid} is figure {best + 1}/{len(figs)} (likeness {sims[best]:.2f}) — protected", flush=True)
    except Exception as e:
        print(f"[vision_qc] cast protection unavailable ({type(e).__name__}: {str(e)[:120]})", flush=True)
    return out


async def locate_extra(story: dict, chunk: dict, frame: Path) -> dict:
    """Whole-body box (0-1000) of the figure to REMOVE from a still with an extra or duplicated character, so the repair
    can inpaint just that region (owner 2026-10-22: correct only what is defective). The vision model only DESCRIBES
    (who, one-word pose, box); the choice is made here — asked to choose, the 8B model removed the kneeling Muchukunda
    who performed the action and kept the stiff standing reference copy (2026-10-23). {} when unsure."""
    from services import scene_direction
    cast = scene_direction.cast_chars(story, chunk)
    names = [str(c.get("name") or "") for c in cast]
    figs = await figure_boxes(story, chunk, frame)
    if scene_direction.allows_extras(chunk, story):
        # a crowd is allowed here: only the extra COPIES of a cast member go, never the crowd (the best match stays)
        sims = cast_similarity(story, chunk, frame, figs)
        drop = []
        for cid, ix in assign_copies(sims).items():
            if len(ix) > 1:
                keep = max(ix, key=lambda f: sims[cid][f])
                drop += [f for f in ix if f != keep]
        if not drop:
            return {}
        picks = [figs[f] for f in drop]
        descs = []
        for f in picks:
            cx = (f["box"][0] + f["box"][2]) / 2
            side = "on the left" if cx < 380 else "on the right" if cx > 620 else "in the middle"
            descs.append(f"the second {f.get('who') or 'copy'} {side}")
        return {"box": [int(v) for v in picks[0]["box"]], "boxes": [[int(v) for v in f["box"]] for f in picks],
                "count": len(picks), "which": "duplicate copy of a cast member (crowd kept)",
                "describe": " and ".join(descs)}
    low = lambda x: str(x or "").strip().lower()
    known = {low(n) for n in names}
    # EVERY figure to remove in one edit (2026-10-23: one removal per round, two rounds, could never clear a procession
    # of five walkers; scenes 18/28/39/42 ran the whole ladder and still failed): all strangers + extra copies
    picks, whys = [], []
    for f in figs:
        if not any(k and (k in low(f.get("who")) or low(f.get("who")) in k) for k in known):
            picks.append(f)
            whys.append(f"{f.get('who') or 'unknown person'} ({f.get('pose')}), not in the cast")
    event = low((chunk.get("storyboard") or {}).get("event") or chunk.get("video_prompt") or chunk.get("visual"))
    wanted = [w for w in POSES if w in event and w != "stand"]
    for n in names:
        copies = [f for f in figs if f not in picks and (low(n) in low(f.get("who")) or low(f.get("who")) in low(n))]
        if len(copies) < 2:
            continue
        keep = next((f for f in copies if any(w in low(f.get("pose")) for w in wanted)), None) if wanted else None
        if keep is None:  # no action pose to match: the stiff standing copy is usually the pasted reference
            keep = next((f for f in copies if "stand" not in low(f.get("pose"))), copies[0])
        for f in copies:
            if f is not keep:
                picks.append(f)
                whys.append(f"second {n} ({f.get('pose')}); kept the one {keep.get('pose')}")
    # never remove a cast member: the 8B labels real characters "unknown" (ladder bench 2026-10-24 removed Muchukunda,
    # Kalayavana and the only Krishna from 3 of 10 stills). Each figure is matched to the cast portraits with DINOv2;
    # the best match of every cast member is protected.
    protected = _protect_cast(story, chunk, frame, figs)
    keep_idx = [k for k, f in enumerate(picks) if id(f) not in protected]
    picks, whys = [picks[k] for k in keep_idx], [whys[k] for k in keep_idx]
    # more than 60 % of the frame is not a safe local removal
    keep_idx = [k for k, f in enumerate(picks) if (f["box"][2] - f["box"][0]) * (f["box"][3] - f["box"][1]) <= 600_000]
    picks, whys = [picks[k] for k in keep_idx], [whys[k] for k in keep_idx]
    if not picks:
        return {}

    def _desc(f):
        cx = (f["box"][0] + f["box"][2]) / 2
        side = "on the left" if cx < 380 else "on the right" if cx > 620 else "in the middle"
        who = f.get("who") if low(f.get("who")) not in ("", "unknown") else "person"
        pose = str(f.get("pose") or "").strip()
        return f"the {pose + ' ' if pose and pose != 'other' else ''}{who} {side}"
    descs = [_desc(f) for f in picks]
    describe = descs[0] if len(descs) == 1 else ", ".join(descs[:-1]) + " and " + descs[-1]
    return {"box": [int(v) for v in picks[0]["box"]], "boxes": [[int(v) for v in f["box"]] for f in picks],
            "count": len(picks), "which": "; ".join(whys)[:200], "describe": describe}
