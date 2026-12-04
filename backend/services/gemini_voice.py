"""Gemini TTS for whole videos on the free tier (owner 2026-11-21 chose Gemini narrators: Charon, Algenib, Gacrux,
Orus, Sadaltager, Sulafat).

The free tier allows only a few TTS requests per key and model a day, and a video has 30-60 lines. So consecutive
lines go into ONE request as paragraphs (narrator, plus at most one character through Gemini's two-speaker mode),
the answer is cut back into lines at its paragraph pauses, and every cut is checked against the expected lengths —
a batch that does not split cleanly is not used (its lines are voiced one per request instead).

Every request is counted per key and model in db.settings "gemini_tts" (days in Google's Pacific quota day). A daily
429 marks that key+model used up for the day; a 401/403 key is set aside. One video stays on one model (voices sound a
little different across model generations)."""
import asyncio
import base64
import hashlib
import os
import re
import subprocess
import wave
from pathlib import Path

import httpx

from db import db
from services import gemini

MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_TTS_MODELS", "gemini-2.5-flash-preview-tts,gemini-3.8-flash-tts,gemini-3.1-flash-tts-preview").split(",") if m.strip()]
RPD = int(os.environ.get("GEMINI_TTS_RPD", "15"))          # assumed free requests per key+model a day (429 corrects it)
MIN_GAP_S = float(os.environ.get("GEMINI_TTS_MIN_GAP_S", "21"))  # free tier ~3 requests a minute per key
BATCH_CHARS = int(os.environ.get("GEMINI_TTS_BATCH_CHARS", "1100"))
BATCH_LINES = int(os.environ.get("GEMINI_TTS_BATCH_LINES", "8"))
LEDGER = {"key": "gemini_tts"}
SR = 24000
_LAST: dict = {}   # key id -> monotonic time of its last request (this process)


def _kid(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:8]


def _field(kid: str, model: str) -> str:
    return f"{kid}:{model.replace('.', '_')}"


def keys() -> list:
    return [k for k in gemini.gemini_keys() if gemini._SPENT.get(k) != "forever"]


async def used_today() -> dict:
    doc = await db.settings.find_one(LEDGER) or {}
    return ((doc.get("days") or {}).get(gemini._quota_day()) or {})


async def capacity(model: str) -> int:
    """Requests still available today on this model across all live keys."""
    used = await used_today()
    return sum(max(0, RPD - int(used.get(_field(_kid(k), model), 0))) for k in keys())


async def pick_model(need: int) -> str:
    """The first model (in preference order) with room for `need` requests today; '' when none has."""
    for m in MODELS:
        if await capacity(m) >= need:
            return m
    return ""


async def _reserve(kid: str, model: str) -> bool:
    day = gemini._quota_day()
    f = f"days.{day}.{_field(kid, model)}"
    await db.settings.update_one(LEDGER, {"$setOnInsert": LEDGER}, upsert=True)
    res = await db.settings.update_one({**LEDGER, f: {"$not": {"$gte": RPD}}}, {"$inc": {f: 1}})
    return bool(res.modified_count)


async def _give_back(kid: str, model: str, daily: bool):
    day = gemini._quota_day()
    f = f"days.{day}.{_field(kid, model)}"
    await db.settings.update_one(LEDGER, {"$max": {f: RPD}} if daily else {"$inc": {f: -1}})


# ── one request ────────────────────────────────────────────────────────────────────────────────────────────────────
def _speech_config(voices: dict) -> dict:
    """voices = {speaker label: Gemini voice name}; one entry → single voice, two → two-speaker mode."""
    if len(voices) == 1:
        return {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": next(iter(voices.values()))}}}
    return {"multiSpeakerVoiceConfig": {"speakerVoiceConfigs": [
        {"speaker": label, "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": v}}} for label, v in voices.items()]}}


async def speak(text: str, voices: dict, model: str, out_wav: Path) -> float:
    """One TTS request on any key with quota for `model`. Raises when no key can take it."""
    last = "no key with TTS quota left today"
    async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=30)) as client:
        for key in sorted(keys(), key=lambda k: _LAST.get(_kid(k), -1e9)):
            kid = _kid(key)
            if not await _reserve(kid, model):
                continue
            wait = MIN_GAP_S - (asyncio.get_running_loop().time() - _LAST.get(kid, -1e9))
            if wait > 0:
                await asyncio.sleep(wait)
            _LAST[kid] = asyncio.get_running_loop().time()
            body = {"contents": [{"parts": [{"text": text}]}],
                    "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": _speech_config(voices)}}
            try:
                r = await client.post(f"{gemini.BASE}/models/{model}:generateContent", headers={"x-goog-api-key": key},
                                      json=body)
            except httpx.TimeoutException:
                last = f"{model}: timeout"
                continue
            if r.status_code == 200:
                parts = ((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
                audio = next((p["inlineData"]["data"] for p in parts if "inlineData" in p), None)
                if not audio:
                    last = f"{model}: no audio in the answer"
                    continue
                out_wav.parent.mkdir(parents=True, exist_ok=True)
                with wave.open(str(out_wav), "wb") as f:
                    f.setnchannels(1)
                    f.setsampwidth(2)
                    f.setframerate(SR)
                    f.writeframes(base64.b64decode(audio))
                from services.media import ffprobe_duration
                return ffprobe_duration(out_wav)
            last = f"{model}: {r.status_code} {r.text[:160]}".replace(key, "<key>")
            if r.status_code in (401, 403):
                await _give_back(kid, model, daily=False)
                gemini.mark_key_spent(key, forever=True)
            elif r.status_code == 429:
                await _give_back(kid, model, daily=any(s in r.text for s in ("PerDay", "per day", "perDay")))
            elif r.status_code >= 500:
                await _give_back(kid, model, daily=False)
    raise RuntimeError(last)


# ── batching and splitting ─────────────────────────────────────────────────────────────────────────────────────────
def batches(lines: list, narrator_label: str = "Narrator", max_voices: int = 2) -> list:
    """lines = [{"key", "speaker", "voice", "text"}] in order → batches of consecutive lines with at most two distinct
    voices (one of them the narrator), BATCH_LINES lines and BATCH_CHARS characters."""
    out, cur, voices, chars = [], [], {}, 0
    for ln in lines:
        v = ln["voice"]
        new_voice = v not in voices.values()
        if cur and (len(cur) >= BATCH_LINES or chars + len(ln["text"]) > BATCH_CHARS
                    or (new_voice and len(voices) >= max_voices)):
            out.append({"lines": cur, "voices": voices})
            cur, voices, chars = [], {}, 0
        if v not in voices.values():
            voices[ln["speaker"] if ln["speaker"] not in voices else f"{ln['speaker']}2"] = v
        cur.append(ln)
        chars += len(ln["text"])
    if cur:
        out.append({"lines": cur, "voices": voices})
    return out


def prompt(batch: dict, direction: str, model: str = "gemini-2.5") -> str:
    """The request text: a reading direction, then one paragraph per line (two-speaker mode: 'Label: text').
    The 3.x TTS models READ the direction aloud (Ages of India pilot 2026-11-22: "Read like a seasoned history
    documentary narrator…" was narrated) — they get the script text alone."""
    labels = {v: k for k, v in batch["voices"].items()}
    multi = len(batch["voices"]) > 1
    paras = [(f"{labels[ln['voice']]}: " if multi else "") + ln["text"].strip() for ln in batch["lines"]]
    if not model.startswith("gemini-2.5"):
        return "\n\n".join(paras)
    return (f"{direction}. Read every paragraph exactly as written, in order, and pause for two full seconds between "
            f"paragraphs.\n\n" + "\n\n".join(paras))


def silences(wav: Path, noise_db: int = -38, min_sil: float = 0.45) -> list:
    out = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(wav), "-af",
                          f"silencedetect=noise={noise_db}dB:d={min_sil}", "-f", "null", "-"],
                         capture_output=True, text=True, timeout=120).stderr
    res, start = [], None
    for line in out.splitlines():
        m = re.search(r"silence_start: (-?[\d.]+)", line)
        if m:
            start = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end: ([\d.]+)", line)
        if m and start is not None:
            res.append((start, float(m.group(1))))
            start = None
    return res


def cut_points(sil: list, weights: list, total: float, tolerance: float = 0.45) -> list | None:
    """Boundaries (seconds) between len(weights) lines: one silence per boundary, in order, each the longest pause
    near where the text lengths put it. None when the pauses do not match the lines (the batch is not used)."""
    n = len(weights)
    if n == 1:
        return []
    inner = [(a, b) for a, b in sil if a > 0.2 and b < total - 0.2]
    if len(inner) < n - 1:
        return None
    w = [max(1, x) for x in weights]
    expected = [sum(w[:k + 1]) / sum(w) * total for k in range(n - 1)]
    cuts, prev = [], 0.0
    for k, e in enumerate(expected):
        window = tolerance * total * w[k] / sum(w) + 1.5
        cands = [(b - a, (a + b) / 2) for a, b in inner if (a + b) / 2 > prev + 0.3 and abs((a + b) / 2 - e) <= window]
        if not cands:
            return None
        cands.sort(key=lambda c: (-c[0], abs(c[1] - e)))
        cuts.append(cands[0][1])
        prev = cands[0][1]
    lens = [b - a for a, b in zip([0.0] + cuts, cuts + [total])]
    exp = [x / sum(w) * total for x in w]
    if any(not (0.45 <= got / e <= 2.0) for got, e in zip(lens, exp)):
        return None
    return cuts


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen " \
        "seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _say(n: int) -> str:
    """Digits as an English narrator says them (years in pairs: 1565 → fifteen sixty five)."""
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if 1100 <= n <= 2099 and n % 100 != 0:   # a year
        return _say(n // 100) + " " + (_say(n % 100) if n % 100 >= 10 else "oh " + _ONES[n % 100])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + _say(n % 100))
    if n < 1_000_000:
        return _say(n // 1000) + " thousand" + ("" if n % 1000 == 0 else " " + _say(n % 1000))
    return str(n)


def _skel(text: str, lang: str) -> str:
    if lang == "hi":
        from services.voice_qc import skeleton
        return skeleton(text)
    text = re.sub(r"\d[\d,]*", lambda m: " " + _say(int(m.group(0).replace(",", ""))) + " " if
                  m.group(0).replace(",", "").isdigit() else m.group(0), str(text or ""))
    return re.sub(r"[^a-z]", "", text.lower())


async def words(wav: Path, lang: str) -> list:
    """[{"w", "s", "e"}] from faster-whisper (CPU, env asr-v001; ~25 s for a 45 s batch)."""
    import json
    from services import voice_qc
    tool = Path(__file__).resolve().parent.parent / "tools" / "asr_words.py"
    err = ""
    for attempt in range(2):  # an empty run (killed / out of memory under render load) is retried once
        proc = await asyncio.create_subprocess_exec(str(voice_qc.PY), str(tool), str(wav), lang,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, e = await asyncio.wait_for(proc.communicate(), timeout=600)
        lines = out.decode().strip().splitlines()
        if proc.returncode == 0 and lines:
            return json.loads(lines[-1])
        err = f"exit {proc.returncode}: {e.decode()[-200:]}"
    raise RuntimeError(f"speech recognizer gave no words ({err})")


def align(heard: list, texts: list, lang: str, sil: list, min_ratio: float = 0.55) -> list | None:
    """Cut times between lines from word timestamps: each line's sounds (consonant skeleton for Hindi, letters for
    English) are matched against the transcript; the cut sits in the gap after the line's last word (snapped to a
    pause there). None when any line's part of the transcript does not match the line (the batch is not used).
    2026-11-21: Gemini ignores 'pause between paragraphs' — its line pauses equal its '...' pauses, so pauses alone
    cannot place the cuts."""
    import difflib
    if len(texts) == 1:
        return []
    exp = [_skel(t, lang) for t in texts]
    E = "".join(exp)
    owner, S = [], ""
    for k, w in enumerate(heard):
        sk = _skel(w["w"], lang)
        S += sk
        owner += [k] * len(sk)
    if not E or not S:
        return None
    blocks = difflib.SequenceMatcher(None, E, S, autojunk=False).get_matching_blocks()

    def to_s(pos: int) -> int:
        """position in E → position in S (through the matching blocks, interpolated between them)."""
        prev = (0, 0)
        for a, b, size in blocks:
            if a <= pos < a + size:
                return b + (pos - a)
            if a > pos:
                (pa, pb), (na, nb) = prev, (a, b)
                return pb + round((pos - pa) * (nb - pb) / max(1, na - pa))
            prev = (a + size, b + size)
        return len(S)

    cuts, ends, pos = [], [], 0
    for e in exp[:-1]:
        pos += len(e)
        j = min(max(1, to_s(pos)), len(S) - 1)
        k = owner[j]                       # first word of the next line
        if owner[j - 1] == k:              # the boundary fell inside a word: cut after that word
            k = min(k + 1, len(heard) - 1)
        t = (heard[k - 1]["e"] + heard[k]["s"]) / 2
        near = [((a + b) / 2, abs((a + b) / 2 - t)) for a, b in sil if a - 0.25 <= t <= b + 0.25]
        cuts.append(min(near, key=lambda x: x[1])[0] if near else t)
        ends.append(k)
    if any(b <= a for a, b in zip(cuts, cuts[1:])):
        return None
    # each line's slice of the transcript must sound like the line
    bounds = [0] + ends + [len(heard)]
    for n, e in enumerate(exp):
        got = "".join(_skel(w["w"], lang) for w in heard[bounds[n]:bounds[n + 1]])
        if difflib.SequenceMatcher(None, e, got, autojunk=False).ratio() < min_ratio:
            return None
    return cuts


async def extract(wav: Path, a: float, b: float, out: Path):
    from services.media import run_ffmpeg
    out.parent.mkdir(parents=True, exist_ok=True)
    await run_ffmpeg("ffmpeg", "-y", "-ss", f"{max(0.0, a):.3f}", "-to", f"{b:.3f}", "-i", str(wav), "-af",
                     "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,areverse,"
                     "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.12,areverse",
                     "-ar", "44100", "-ac", "1", str(out))


async def voice_lines(lines: list, model: str, direction: str, work: Path, lang: str = "hi") -> dict:
    """{line key: wav path} for every line it managed. A batch that does not split cleanly is retried line by line;
    lines that still fail are left out (the caller voices them another way)."""
    done = {}
    # two-speaker requests work on gemini-2.5-*-tts; the 3.x TTS models want speech_metadata per text part
    # (400 "Multi-speaker generation requests must specify speech_metadata.speaker", 2026-11-22) — one voice per batch
    two = model.startswith("gemini-2.5")
    for n, b in enumerate(batches(lines, max_voices=2 if two else 1)):
        raw = work / f"batch-{n:03d}.wav"
        try:
            total = await speak(prompt(b, direction, model), b["voices"], model, raw)
        except Exception as e:
            print(f"[gemini-voice] batch {n} failed: {str(e)[:160]}", flush=True)
            continue
        cuts = []
        if len(b["lines"]) > 1:
            heard = []
            try:
                heard = await words(raw, lang)
                cuts = align(heard, [ln["text"] for ln in b["lines"]], lang, silences(raw, -35, 0.25))
            except Exception as e:
                print(f"[gemini-voice] batch {n}: alignment failed ({str(e)[:160]})", flush=True)
                cuts = None
            if cuts is None:  # kept for diagnosis: what was heard against what was asked
                import json as _json
                (work / f"batch-{n:03d}.align.json").write_text(_json.dumps(
                    {"lang": lang, "texts": [ln["text"] for ln in b["lines"]], "heard": heard}, ensure_ascii=False))
        if cuts is None and len(b["lines"]) > 1:
            print(f"[gemini-voice] batch {n}: its words did not match {len(b['lines'])} lines — voicing them singly",
                  flush=True)
            for k, ln in enumerate(b["lines"]):
                one = work / f"batch-{n:03d}-{k:02d}.wav"
                try:
                    d = await speak(prompt({"lines": [ln], "voices": {ln["speaker"]: ln["voice"]}}, direction, model),
                                    {ln["speaker"]: ln["voice"]}, model, one)
                    out = work / f"line-{ln['key']}.wav"
                    await extract(one, 0.0, d, out)
                    done[ln["key"]] = out
                except Exception as e:
                    print(f"[gemini-voice] line {ln['key']} failed: {str(e)[:160]}", flush=True)
            continue
        edges = [0.0] + (cuts or []) + [total]
        for k, ln in enumerate(b["lines"]):
            out = work / f"line-{ln['key']}.wav"
            await extract(raw, edges[k], edges[k + 1], out)
            done[ln["key"]] = out
    return done
