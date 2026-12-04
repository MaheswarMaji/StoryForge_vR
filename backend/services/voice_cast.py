"""Voice casting for a video (owner 2026-11-21): one narrator per video, rotating through the channel's list
(channel.narrator_rotation), and a different, gender-matched voice for every character who speaks. Speed and loudness
are evened out across voices.

ensure(story, channel)   decided ONCE per video and recorded in story.media.voice_cast — a repair or a scene redo
                         reuses the same voices:
                           narrator   next voice of the rotation (a Gemini narrator needs enough free requests for the
                                      whole video today, else the next local voice of the rotation narrates it)
                           speakers   which part of each line is a character's own words (local model; every quoted
                                      span must be an exact piece of the line, else the line stays narration)
                           voices     each speaking character → a voice of its gender/age, never the narrator's; the
                                      same character keeps its voice across videos (db.settings character_voices)
prepare(ctx, setp)       voices every line before drawing starts: Gemini lines batched (services/gemini_voice),
                         Chatterbox in one GPU session, XTTS on the CPU; lines Gemini could not voice fall back to a local
                         voice of the same gender for the WHOLE video (never two narrators in one video)
synthesize(ctx, chunk, aud)   the scene's narration from that work + Whisper QC (one re-voice in the same voice)

Voice specs: gemini:<Name>[@indian], chatterbox:default, xtts:<speaker name>, kokoro:<voice>."""
import asyncio
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

from db import db
from models import utcnow
from services.ocr import MEDIA_ROOT

# ── voices ─────────────────────────────────────────────────────────────────────────────────────────────────────────
# genders of the narrators were measured from the audition samples (median pitch, 2026-11-21: Gacrux 121 Hz = male)
GENDER = {
    "gemini:Charon": "male", "gemini:Algenib": "male", "gemini:Gacrux": "male", "gemini:Orus": "male",
    "gemini:Sadaltager": "male", "gemini:Sulafat": "female", "chatterbox:default": "female",
    "xtts:Damien Black": "male", "kokoro:hm_omega": "male", "kokoro:hf_alpha": "female",
}
DEFAULT_ROTATION = {
    "hi": ["gemini:Charon", "gemini:Algenib", "gemini:Gacrux", "gemini:Orus", "gemini:Sadaltager", "gemini:Sulafat",
           "chatterbox:default", "xtts:Damien Black"],
    "en": ["gemini:Charon@indian", "gemini:Sadaltager@indian"],
}
LOCAL_FALLBACK = {"male": "xtts:Damien Black", "female": "chatterbox:default"}
# character voices (Google's published genders; every generated line is pitch-checked against the character's gender)
GEMINI_CHARS = {
    "male": ["Fenrir", "Iapetus", "Enceladus", "Umbriel", "Rasalgethi", "Alnilam", "Schedar", "Achird", "Zubenelgenubi",
             "Algieba", "Sadachbia", "Puck", "Charon", "Algenib", "Gacrux", "Orus", "Sadaltager"],
    "female": ["Kore", "Aoede", "Despina", "Erinome", "Vindemiatrix", "Callirrhoe", "Autonoe", "Pulcherrima", "Achernar",
               "Laomedeia", "Leda", "Zephyr", "Sulafat"],
    "child": ["Leda", "Zephyr", "Achernar"],
}
XTTS_CHARS = {
    "male": ["Viktor Eka", "Craig Gutsy", "Baldur Sanjin", "Abrahan Mack", "Torcull Diarmuid", "Ludvig Milivoj",
             "Kumar Dahl", "Aaron Dreschner", "Royston Min", "Andrew Chipper"],
    "female": ["Ana Florence", "Claribel Dervla", "Gracie Wise", "Sofia Hellen", "Tammie Ema", "Alison Dietlinde",
               "Brenda Stern", "Henriette Usha"],
    "child": ["Gracie Wise", "Tammie Ema"],
}
DIRECTION = {
    "hi": ("Read in Hindi like a seasoned, warm Indian kathavachak telling a gripping ancient legend to a spellbound "
           "audience: resonant, unhurried, dramatic pauses at ellipses, hushed for mystery, rising for danger; "
           "characters speak their own lines with feeling"),
    "en": ("Read like a seasoned history documentary narrator: calm authority, unhurried, a short pause before "
           "reveals; characters speak their own lines with feeling"),
    "indian": " with a warm, educated Indian English accent",
}
TARGET_CPS = {"hi": float(os.environ.get("VOICE_TARGET_CPS_HI", "13.0")),
              "en": float(os.environ.get("VOICE_TARGET_CPS_EN", "15.0"))}
TEMPO_MIN, TEMPO_MAX = 0.80, 1.15  # measured 2026-11-21: Hindi voices 10.8 (Sulafat) to 19.5 (Chatterbox) chars/s
FEMALE_HZ = 165.0   # median pitch above this reads as a female voice
MALE_MAX_HZ, FEMALE_MIN_HZ = 185.0, 150.0   # per-character verdicts leave room for shouting / soft speech


def _sane_length(seconds: float, text: str, lang: str) -> bool:
    """A voiced part is not more than ~2x what its text needs (or a 3 s floor for one-word lines)."""
    need = len(_norm(text)) / max(8.0, TARGET_CPS.get(lang, 13.0))
    return seconds <= max(3.0, need * 2.2 + 1.0)


def engine(spec: str) -> str:
    return str(spec or "").split(":", 1)[0]


def gender_of(spec: str) -> str:
    return GENDER.get(str(spec).split("@")[0], "male")


def enabled(channel: dict) -> bool:
    return bool(channel.get("narrator_rotation"))


# ── who speaks ─────────────────────────────────────────────────────────────────────────────────────────────────────
FEMALE_WORDS = re.compile(r"\b(woman|women|girl|queen|princess|goddess|mother|wife|daughter|sister|maiden|lady|devi|"
                          r"rani|mata|she|her)\b|देवी|रानी|माता|पत्नी|पुत्री|बेटी|राजकुमारी|स्त्री|लड़की|बहन", re.I)
CHILD_WORDS = re.compile(r"\b(child|boy|girl|young prince|kid|infant|baby)\b|बालक|बालिका|बच्चा|बच्ची|शिशु", re.I)


def guess_gender(char: dict) -> tuple:
    text = f"{char.get('name', '')} {char.get('description', '')}"
    return ("female" if FEMALE_WORDS.search(text) else "male"), ("child" if CHILD_WORDS.search(text) else "adult")


def _norm(s: str) -> str:
    return " ".join(str(s or "").split())


def split_parts(text: str, speech: list) -> list:
    """[{who, text}] for one line: the character spans (exact pieces of the line) and the narration around them."""
    text = _norm(text)
    spans = []
    for sp in speech:
        piece = _norm(sp.get("text"))
        k = text.find(piece) if piece else -1
        if k < 0 or any(a < k + len(piece) and k < b for a, b, _ in spans):
            continue
        spans.append((k, k + len(piece), sp["who"]))
    spans.sort()
    parts, cur = [], 0
    for a, b, who in spans:
        pre = text[cur:a].strip(" ,–—-:")
        if re.search(r"\w", pre):
            parts.append({"who": "N", "text": pre})
        parts.append({"who": who, "text": text[a:b].strip()})
        cur = b
    rest = text[cur:].strip(" ,–—-:")
    if re.search(r"\w", rest):
        parts.append({"who": "N", "text": rest})
    return parts or [{"who": "N", "text": text}]


SPEAKER_SYSTEM = ("You mark who speaks in a narrated story script. The narrator tells the story; a character speaks only "
                  "their own direct words (first person, addressing someone, an exclamation in their voice). Return "
                  "JSON only.")


async def attribute(story: dict) -> dict:
    """{"characters": {id: {gender, age}}, "parts": {i: [{who, text}]}} — local model, one call for the script."""
    from services import llm
    chunks = (story.get("script") or {}).get("chunks") or []
    cast = [{"id": c.get("id"), "name": c.get("name"), "about": str(c.get("description") or "")[:160]}
            for c in story.get("characters") or [] if c.get("id")]
    lines = [{"i": i, "text": _norm(c.get("voiceover"))} for i, c in enumerate(chunks)
             if not c.get("excluded") and _norm(c.get("voiceover"))]
    prompt = (f"CHARACTERS: {json.dumps(cast, ensure_ascii=False)}\n\nLINES:\n{json.dumps(lines, ensure_ascii=False)}\n\n"
              "For every line that contains a character's own spoken words, give the speaker id (from CHARACTERS) and "
              "the EXACT words they speak, copied character for character from the line (the whole line when all of "
              "it is their speech). Lines that are pure narration are left out. Also give every character's gender "
              "(male/female) and age (child/adult/old).\n"
              'Return {"speech": [{"i": 3, "who": "kalayavana", "text": "..."}], '
              '"characters": [{"id": "kalayavana", "gender": "male", "age": "adult"}]}')
    res = {}
    # Gemini Flash first (one text request per video; within the non-script share of the daily quota): the shared
    # local model queue made calls wait over an hour on 2026-11-21. The local model is the fallback.
    from services import gemini
    try:
        res = await gemini.chat_json(SPEAKER_SYSTEM, prompt, session="speakers", retries=1) or {}
    except Exception as e:
        print(f"[voice-cast] Gemini speaker marking unavailable ({str(e)[:120]}) — local model", flush=True)
        try:
            res = await llm.ask_json(SPEAKER_SYSTEM, prompt, session="speakers", retries=1, prefer_local=True,
                                     model=os.environ.get("OLLAMA_SCRIPT_MODEL", "")) or {}
        except Exception as e2:
            print(f"[voice-cast] speaker marking failed ({str(e2)[:120]}) — narration only", flush=True)
    if not isinstance(res, dict):
        res = {}
    ids = {c["id"] for c in cast}
    chars = {}
    for c in story.get("characters") or []:
        g, a = guess_gender(c)
        chars[c.get("id")] = {"gender": g, "age": a}
    for row in res.get("characters") or []:
        if isinstance(row, dict) and row.get("id") in ids:
            g = row.get("gender") if row.get("gender") in ("male", "female") else chars[row["id"]]["gender"]
            a = row.get("age") if row.get("age") in ("child", "adult", "old") else chars[row["id"]]["age"]
            chars[row["id"]] = {"gender": g, "age": a}
    by_line = {}
    for row in res.get("speech") or []:
        if isinstance(row, dict) and isinstance(row.get("i"), int) and row.get("who") in ids and row.get("text"):
            by_line.setdefault(row["i"], []).append(row)
    parts = {}
    for ln in lines:
        p = split_parts(ln["text"], by_line.get(ln["i"], []))
        if any(x["who"] != "N" for x in p):
            parts[str(ln["i"])] = p
    return {"characters": chars, "parts": parts}


# ── who sounds like what ───────────────────────────────────────────────────────────────────────────────────────────
def _char_key(story: dict, cid: str) -> str:
    c = next((c for c in story.get("characters") or [] if c.get("id") == cid), {})
    return str(c.get("library_id") or c.get("name") or cid).strip().lower().replace(".", "_")


async def assign_characters(story: dict, chars: dict, speakers: set, narrator: str, family: str) -> dict:
    """{character id: voice spec}: same voice for the same character across videos; distinct within a video."""
    doc = await db.settings.find_one({"key": "character_voices"}) or {}
    known = doc.get("voices") or {}
    taken = {narrator.split("@")[0]}
    out, new = {}, {}
    pools = GEMINI_CHARS if family == "gemini" else XTTS_CHARS
    prefix = "gemini:" if family == "gemini" else "xtts:"
    for cid in sorted(speakers):
        info = chars.get(cid) or {"gender": "male", "age": "adult"}
        group = "child" if info.get("age") == "child" else info.get("gender", "male")
        key = _char_key(story, cid)
        prev = (known.get(key) or {}).get(family)
        if prev and prev not in taken and gender_ok(prev, group, family):
            out[cid] = prev
        else:
            seed = int(hashlib.sha1(key.encode()).hexdigest(), 16)
            pool = [prefix + v for v in pools[group]]
            pick = next((pool[(seed + k) % len(pool)] for k in range(len(pool))
                         if pool[(seed + k) % len(pool)] not in taken), pool[seed % len(pool)])
            out[cid] = pick
            new[f"voices.{key}.{family}"] = pick
        taken.add(out[cid])
    if new:
        await db.settings.update_one({"key": "character_voices"}, {"$set": new}, upsert=True)
    return out


def gender_ok(spec: str, group: str, family: str) -> bool:
    name = spec.split(":", 1)[-1]
    pools = GEMINI_CHARS if family == "gemini" else XTTS_CHARS
    return name in pools.get(group, []) or (group != "child" and name in pools.get("male" if group == "male" else "female", []))


async def _next_narrator(channel: dict) -> tuple:
    rot = channel.get("narrator_rotation") or []
    doc = await db.settings.find_one_and_update({"key": "voice_rotation"}, {"$inc": {f"next.{channel['_id']}": 1}},
                                                upsert=True, return_document=False) or {}
    k = int(((doc.get("next") or {}).get(str(channel["_id"])) or 0))
    return rot[k % len(rot)], k % len(rot)


def _need_requests(story: dict, parts: dict) -> int:
    from services import gemini_voice
    chunks = (story.get("script") or {}).get("chunks") or []
    chars = sum(len(str(c.get("voiceover") or "")) for c in chunks if not c.get("excluded"))
    switches = len(parts)
    return int((chars / gemini_voice.BATCH_CHARS + switches / 2 + 1) * 1.4) + 2


async def ensure(story: dict, channel: dict) -> dict:
    """The video's voice cast (decided once, recorded)."""
    m = story.get("media") or {}
    if (m.get("voice_cast") or {}).get("narrator"):
        return m["voice_cast"]
    from services import gemini_voice
    lang = str(channel.get("language") or "hi").split("-")[0]
    narrator, slot = await _next_narrator(channel)
    who = await attribute(story)
    need = _need_requests(story, who["parts"])
    model, note = "", ""
    if engine(narrator) == "gemini":
        model = await gemini_voice.pick_model(need)
        if not model:  # not enough free Gemini requests today for the whole video: the rotation's local voice
            rot = channel.get("narrator_rotation") or []
            local = next((v for v in rot[slot:] + rot[:slot] if engine(v) != "gemini"), LOCAL_FALLBACK[gender_of(narrator)])
            note = f"{narrator} wanted, but Gemini has fewer than {need} TTS requests left today — {local} narrates"
            narrator = local
    family = "gemini" if engine(narrator) == "gemini" else "xtts"
    speakers = {p["who"] for ps in who["parts"].values() for p in ps if p["who"] != "N"}
    chars = await assign_characters(story, who["characters"], speakers, narrator, family)
    # the channel's speaking speed (owner 2026-12-04: "storytelling speed appears little slow … 1.2x"), fixed per video
    speed = max(0.8, min(1.5, float(channel.get("voice_speed") or 1.0)))
    cast = {"narrator": narrator, "lang": lang, "model": model, "slot": slot, "characters": chars, "speed": speed,
            "genders": who["characters"], "parts": who["parts"], "note": note, "decided_at": utcnow().isoformat()}
    await db.stories.update_one({"_id": story["_id"]}, {"$set": {"media.voice_cast": cast}})
    print(f"[voice-cast] {story['_id']}: narrator {narrator}{' (' + model + ')' if model else ''}, characters {chars}"
          + (f" — {note}" if note else ""), flush=True)
    return cast


def parts_of(cast: dict, i: int, chunk: dict) -> list:
    """[{who, text, voice}] for line i."""
    ps = (cast.get("parts") or {}).get(str(i))
    line = _norm(chunk.get("voiceover"))
    if not ps or not all(_norm(p.get("text")) and _norm(p["text"]) in line for p in ps):
        ps = [{"who": "N", "text": line}]  # no speech marked, or the line changed since: all narration
    return [{**p, "voice": cast["narrator"] if p["who"] == "N" else cast["characters"].get(p["who"], cast["narrator"])}
            for p in ps]


# ── making the audio ───────────────────────────────────────────────────────────────────────────────────────────────
def work_dir(story_id: str) -> Path:
    return MEDIA_ROOT / "audio" / story_id / "cast"


def _part_file(story_id: str, i: int, k: int) -> Path:
    return work_dir(story_id) / f"{i:02d}-{k}.wav"


async def _xtts(text: str, lang: str, speaker: str, out: Path) -> bool:
    from services import xtts_worker
    try:
        await xtts_worker.synthesize(_norm(text)[:800], lang, out, speaker=speaker)
        return out.is_file() and out.stat().st_size > 2000
    except Exception as e:
        print(f"[voice-cast] xtts {speaker}: {str(e)[:120]}", flush=True)
        return False


async def _kokoro(text: str, voice: str, out: Path) -> bool:
    from services import router
    try:
        await router._kokoro(_norm(text), voice, out)
        return out.is_file()
    except Exception as e:
        print(f"[voice-cast] kokoro {voice}: {str(e)[:120]}", flush=True)
        return False


async def _comfy_free():
    """Ask the image server to unload its models (it keeps ~12 GB of the GPU between scenes)."""
    import httpx
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            await c.post(os.environ.get("COMFY_URL", "http://127.0.0.1:8188") + "/free",
                         json={"unload_models": True, "free_memory": True})
    except Exception:
        pass


async def _chatterbox(items: list, lang: str) -> set:
    """[(text, out wav)] in ONE GPU session (studio GPU lock held). Returns the outs written."""
    from services import studio_local
    if not items:
        return set()
    job = work_dir("_jobs") / f"cb-{hashlib.sha1(str(items[0][1]).encode()).hexdigest()[:10]}.json"
    job.parent.mkdir(parents=True, exist_ok=True)
    job.write_text(json.dumps({"device": "cuda", "items": [{"text": _norm(t), "out": str(o), "lang": lang}
                                                           for t, o in items]}, ensure_ascii=False))
    py = os.environ.get("CHATTERBOX_PYTHON", os.path.expanduser("~/studio/runtime/envs/chatterbox-v007/bin/python"))
    tool = Path(__file__).resolve().parent.parent / "tools" / "chatterbox_batch.py"
    done = set()
    async with studio_local.gpu():
        await _comfy_free()
        env = {**os.environ, "CUDA_VISIBLE_DEVICES": os.environ.get("CHATTERBOX_GPU", "0")}
        proc = await asyncio.create_subprocess_exec(py, "-I", str(tool), str(job), env=env,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=60 * 60)
        except asyncio.TimeoutError:
            proc.kill()
            out = b""
    for line in out.decode(errors="replace").splitlines():
        if line.startswith("OK "):
            done.add(line.split()[1])
        elif line.startswith("FAIL "):
            print(f"[voice-cast] chatterbox {line[:200]}", flush=True)
    job.unlink(missing_ok=True)
    return done


def _median_hz(wav: Path) -> float:
    import librosa
    import numpy as np
    y, sr = librosa.load(str(wav), sr=16000, duration=12)
    f0, _, _ = librosa.pyin(y, fmin=60, fmax=420, sr=sr, frame_length=1024)
    f0 = f0[~np.isnan(f0)]
    return float(np.median(f0)) if len(f0) else 0.0


def _speech_seconds(wav: Path) -> float:
    from services import captions, media
    total = media.ffprobe_duration(wav)
    return sum(b - a for a, b in captions.speech_regions(wav, total)) or total


async def voice_parts(cast: dict, jobs: list) -> dict:
    """jobs = [(key, text, voice)] → {key: wav}. Every engine family in one pass."""
    from services import gemini_voice
    lang = cast["lang"]
    done = {}
    gem = [j for j in jobs if engine(j[2]) == "gemini"]
    if gem and cast.get("model"):
        lines = [{"key": Path(k).stem, "speaker": "Narrator" if v == cast["narrator"] else re.sub(r"\W", "", v.split(":")[1])[:12],
                  "voice": v.split(":", 1)[1].split("@")[0], "text": t} for k, t, v in gem]
        direction = DIRECTION.get(lang, DIRECTION["en"]) + (DIRECTION["indian"] if "@indian" in cast["narrator"] else "")
        got = await gemini_voice.voice_lines(lines, cast["model"], direction, work_dir(cast["story_id"]) / "gemini",
                                             lang)
        by_stem = {Path(k).stem: k for k, _, _ in gem}
        for stem, path in got.items():
            done[by_stem[stem]] = path
    cb = [(t, Path(k)) for k, t, v in jobs if engine(v) == "chatterbox"]
    for o in await _chatterbox(cb, lang):
        done[o] = Path(o)
    for k, t, v in jobs:
        if k in done:
            continue
        if engine(v) == "xtts":
            if await _xtts(t, lang, v.split(":", 1)[1], Path(k)):
                done[k] = Path(k)
        elif engine(v) == "kokoro":
            if await _kokoro(t, v.split(":", 1)[1], Path(k)):
                done[k] = Path(k)
    return done


async def _finish_part(src: Path, out: Path, tempo: float):
    """Speed evened out + loudness levelled, written as the part's final wav."""
    from services.media import run_ffmpeg
    af = (f"atempo={tempo:.3f}," if abs(tempo - 1) > 0.02 else "") + "loudnorm=I=-17:TP=-1.5:LRA=9"
    await run_ffmpeg("ffmpeg", "-y", "-i", str(src), "-af", af, "-ar", "44100", "-ac", "1", str(out))


async def prepare(ctx: dict, setp=None, single: bool = False):
    """Voice every line that has no narration yet (before drawing). Fills ctx['cast_parts'] = {i: [final part wavs]}."""
    cast = ctx["cast"]
    sid = ctx["story_id"]
    cast["story_id"] = sid
    chunks = ctx["chunks"]
    jobs, owner = [], {}
    for i, c in enumerate(chunks):
        aud = MEDIA_ROOT / "audio" / sid / f"{i:02d}.mp3"
        if c.get("excluded") or not _norm(c.get("voiceover")) or aud.exists():
            continue
        for k, p in enumerate(parts_of(cast, i, c)):
            f = _part_file(sid, i, k)
            if f.with_suffix(".final.wav").exists():
                continue
            jobs.append((str(f), p["text"], p["voice"]))
            owner[str(f)] = (i, k, p)
    if not jobs:
        return
    work_dir(sid).mkdir(parents=True, exist_ok=True)
    if setp:
        await setp(6, f"Voicing {len(jobs)} lines ({cast['narrator']} narrates)")
    got = await voice_parts(cast, jobs)
    # narrator lines Gemini could not voice: the WHOLE video moves to the local voice of the same gender
    missing_n = [k for k, t, v in jobs if k not in got and v == cast["narrator"]]
    if missing_n and single:  # one scene re-voiced mid-render: never a narrator change, the scene keeps its audio
        return
    if missing_n and engine(cast["narrator"]) == "gemini":
        local = LOCAL_FALLBACK[gender_of(cast["narrator"])]
        print(f"[voice-cast] {sid}: {len(missing_n)} narrator lines unvoiced by Gemini — {local} narrates the whole "
              "video", flush=True)
        cast.update(narrator=local, note=f"Gemini ran out mid-video — {local} narrates", model="")
        await db.stories.update_one({"_id": sid}, {"$set": {"media.voice_cast.narrator": local,
                                                             "media.voice_cast.note": cast["note"],
                                                             "media.voice_cast.model": ""}})
        for f in work_dir(sid).glob("*.final.wav"):
            f.unlink()
        return await prepare(ctx, setp)
    # a character Gemini could not voice: that character moves to a local voice for the whole video
    for k, t, v in jobs:
        if k not in got:
            i, n, p = owner[k]
            alt = await assign_characters(ctx["story"], cast.get("genders") or {}, {p["who"]}, cast["narrator"], "xtts")
            if await _xtts(t, cast["lang"], alt[p["who"]].split(":", 1)[1], Path(k)):
                got[k] = Path(k)
    # length sanity, every engine: a line far longer than its text needs is babble (XTTS on short Hindi lines made
    # "अरे! भाग कहाँ रहे हो?" 8.5 s, 2026-11-21) — voiced once more in the same voice, else left for the scene QC
    from services import media as _media
    for k, path in list(got.items()):
        i, n, p = owner[k]
        if not _sane_length(_media.ffprobe_duration(path), p["text"], cast["lang"]):
            print(f"[voice-cast] {sid}: line {i + 1} part {n + 1} is {_media.ffprobe_duration(path):.1f}s for "
                  f"{len(p['text'])} characters — voiced again", flush=True)
            again = await voice_parts(cast, [(k, p["text"], p["voice"])])
            if k in again and _sane_length(_media.ffprobe_duration(again[k]), p["text"], cast["lang"]):
                got[k] = again[k]
    # gender check per CHARACTER (median over all their lines; margins for shouting): Google's lists can be wrong.
    # A per-line check misfired on 2026-11-21 — an angry shout of a male voice measured 216 Hz.
    by_char = {}
    for k, path in got.items():
        i, n, p = owner[k]
        if p["who"] != "N":
            by_char.setdefault(p["who"], []).append(k)
    for who, ks in by_char.items():
        info = (cast.get("genders") or {}).get(who, {})
        want = info.get("gender", "male")
        if info.get("age") == "child":
            continue  # children are voiced high on purpose
        try:
            hz = sorted([await asyncio.to_thread(_median_hz, got[k]) for k in ks])[len(ks) // 2]
        except Exception:
            continue
        wrong = (want == "male" and hz > MALE_MAX_HZ) or (want == "female" and 0 < hz < FEMALE_MIN_HZ)
        if not wrong:
            continue
        voice = owner[ks[0]][2]["voice"]
        family = engine(voice)
        pools = GEMINI_CHARS if family == "gemini" else XTTS_CHARS
        prefix = "gemini:" if family == "gemini" else "xtts:"
        taken = {cast["narrator"].split("@")[0], *cast["characters"].values()}
        alt = next((prefix + v for v in pools[want] if prefix + v not in taken), None)
        print(f"[voice-cast] {sid}: {voice} sounds {'female' if hz > MALE_MAX_HZ else 'male'} ({hz:.0f} Hz median) for "
              f"{who} ({want}) — {alt or 'no other voice'}", flush=True)
        if not alt:
            continue
        again = await voice_parts(cast, [(k, owner[k][2]["text"], alt) for k in ks])
        if all(k in again for k in ks):
            for k in ks:
                got[k] = again[k]
                owner[k] = (owner[k][0], owner[k][1], {**owner[k][2], "voice": alt})
            cast["characters"][who] = alt
            await db.stories.update_one({"_id": sid}, {"$set": {f"media.voice_cast.characters.{who}": alt}})
    # speed: every voice at the channel's speaking rate (chars per second of speech), within a gentle range
    rate = {}
    for k, path in got.items():
        i, n, p = owner[k]
        rate.setdefault(p["voice"], []).append((len(p["text"]), await asyncio.to_thread(_speech_seconds, path)))
    sp = float(cast.get("speed") or 1.0)   # videos voiced before 2026-12-04 have no speed: 1.0, unchanged
    target = TARGET_CPS.get(cast["lang"], 14.0) * sp
    tempo = dict(cast.get("tempo") or {})   # a voice keeps the speed factor measured on its first batch
    for v, rows in rate.items():
        if v in tempo or sum(a for a, _ in rows) < 120:
            continue
        cps = sum(a for a, _ in rows) / max(0.1, sum(b for _, b in rows))
        tempo[v] = max(TEMPO_MIN * sp, min(TEMPO_MAX * sp, target / cps))
    cast["tempo"] = tempo
    await db.stories.update_one({"_id": sid}, {"$set": {"media.voice_cast.tempo": tempo}})
    for k, path in got.items():
        i, n, p = owner[k]
        await _finish_part(path, Path(k).with_suffix(".final.wav"), tempo.get(p["voice"], 1.0))


async def _assemble(sid: str, i: int, n_parts: int, aud: Path) -> bool:
    from services.media import run_ffmpeg
    parts = [_part_file(sid, i, k).with_suffix(".final.wav") for k in range(n_parts)]
    if not all(p.exists() for p in parts):
        return False
    gap = work_dir(sid) / "gap.wav"
    if not gap.exists():
        await run_ffmpeg("ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "0.22", str(gap))
    seq = [str(p) for k, p in enumerate(parts) for p in ([p] if k == 0 else [gap, p])]
    lst = work_dir(sid) / f"{i:02d}.txt"
    lst.write_text("".join(f"file '{s}'\n" for s in seq))
    aud.parent.mkdir(parents=True, exist_ok=True)
    await run_ffmpeg("ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-ar", "44100", "-ac", "2",
                     "-c:a", "libmp3lame", "-q:a", "2", str(aud))
    lst.unlink(missing_ok=True)
    return True


async def synthesize(ctx: dict, chunk: dict, aud: Path) -> float:
    """The scene's narration from the cast (voicing it now if prepare() did not) + Whisper QC, one re-voice."""
    from services import media, voice_qc
    cast, sid, i = ctx["cast"], ctx["story_id"], int(aud.stem)
    parts = parts_of(cast, i, chunk)
    if not await _assemble(sid, i, len(parts), aud):
        await prepare({**ctx, "chunks": [c if k == i else {**c, "excluded": True} for k, c in enumerate(ctx["chunks"])]},
                      single=True)
        if not await _assemble(sid, i, len(parts), aud):
            raise RuntimeError(f"scene {i + 1}: no narration from the voice cast")
    lang = cast["lang"]
    text = chunk.get("voiceover", "")
    qc = await voice_qc.check(aud, lang, text)
    if not qc.get("ok"):  # one re-voice in the SAME voices (never another narrator mid-video)
        print(f"[voice-cast] scene {i + 1}: narration QC {qc.get('ratio')} — re-voicing in the same voices", flush=True)
        keep = aud.with_name(f"{aud.stem}.first{aud.suffix}")
        shutil.copy(aud, keep)
        for k in range(len(parts)):
            _part_file(sid, i, k).with_suffix(".final.wav").unlink(missing_ok=True)
            _part_file(sid, i, k).unlink(missing_ok=True)
        aud.unlink(missing_ok=True)
        await prepare({**ctx, "chunks": [c if k == i else {**c, "excluded": True} for k, c in enumerate(ctx["chunks"])]},
                      single=True)
        if await _assemble(sid, i, len(parts), aud):
            qc2 = await voice_qc.check(aud, lang, text)
            if qc2.get("ratio", 0) >= qc.get("ratio", 0):
                qc = {**qc2, "revoiced": True, "first_ratio": qc.get("ratio")}
                keep.unlink(missing_ok=True)
            else:
                keep.replace(aud)
        else:
            keep.replace(aud)
    await db.stories.update_one({"_id": sid}, {"$set": {f"media.voice_qc.{i}": qc,
                                                         f"media.voice_used.{i}": [p["voice"] for p in parts]}})
    return media.ffprobe_duration(aud)
