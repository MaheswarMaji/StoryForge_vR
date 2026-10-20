"""Narration intelligibility check (run in env studio/runtime/envs/asr-v001): transcribe a TTS file with faster-whisper and
compare it with the script line. Prints JSON {"ratio", "heard"}. Usage: asr_check.py AUDIO LANG TEXT"""
import difflib, json, os, sys
from faster_whisper import WhisperModel

audio, lang, text = sys.argv[1], sys.argv[2], sys.argv[3]
model = WhisperModel(os.environ.get("ASR_MODEL", "small"), device="cpu", compute_type="int8",
                     cpu_threads=int(os.environ.get("ASR_THREADS", "8")),
                     download_root=os.path.expanduser("~/studio/models/asr"))
segs, _ = model.transcribe(audio, language=lang, beam_size=3)
heard = " ".join(s.text.strip() for s in segs)
norm = lambda s: "".join(ch for ch in s.lower() if ch.isalnum())
print(json.dumps({"ratio": round(difflib.SequenceMatcher(None, norm(heard), norm(text)).ratio(), 3), "heard": heard[:400]},
                 ensure_ascii=False))
