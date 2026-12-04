"""Word timestamps of a recording (run in env studio/runtime/envs/asr-v001) — used to cut a batched Gemini narration
back into its lines (services/gemini_voice.align). Prints JSON [{"w", "s", "e"}]. Usage: asr_words.py AUDIO LANG"""
import json
import os
import sys

from faster_whisper import WhisperModel

audio, lang = sys.argv[1], sys.argv[2]
model = WhisperModel(os.environ.get("ASR_MODEL", "large-v3-turbo"), device="cpu", compute_type="int8",
                     cpu_threads=int(os.environ.get("ASR_THREADS", "8")),
                     download_root=os.path.expanduser("~/studio/models/asr"))
segs, _ = model.transcribe(audio, language=lang, beam_size=5, word_timestamps=True, vad_filter=False)
words = [{"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3)} for s in segs for w in (s.words or [])]
print(json.dumps(words, ensure_ascii=False))
