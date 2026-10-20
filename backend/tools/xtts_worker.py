#!/usr/bin/env python
"""Persistent XTTS v2 worker (runs in the separate `xtts` env; the API env's transformers is incompatible with Coqui TTS).

Protocol: one JSON request per stdin line -> one JSON response per stdout line.
  {"id": "...", "text": "...", "lang": "hi", "out": "/path.wav", "speaker_wav": "/clone.wav" | null, "speaker": "Ana Florence"}
  -> {"id": "...", "ok": true} | {"id": "...", "ok": false, "error": "..."}
The model loads once (CPU; the GPU belongs to the studio queue). Other stdout output is redirected to stderr.
"""
import json
import os
import sys

os.environ.setdefault("COQUI_TOS_AGREED", "1")
os.environ["CUDA_VISIBLE_DEVICES"] = ""
_out = sys.stdout
sys.stdout = sys.stderr  # keep library prints off the protocol channel


def main():
    import torch
    from TTS.api import TTS

    torch.set_num_threads(int(os.environ.get("XTTS_THREADS", "8")))
    model = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to("cpu")
    _out.write(json.dumps({"ready": True}) + "\n")
    _out.flush()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        try:
            kw = {"speaker_wav": req["speaker_wav"]} if req.get("speaker_wav") else {"speaker": req.get("speaker") or "Ana Florence"}
            model.tts_to_file(text=req["text"], language=req.get("lang") or "en", file_path=req["out"], **kw)
            resp = {"id": req.get("id"), "ok": True}
        except Exception as e:  # report and keep serving
            resp = {"id": req.get("id"), "ok": False, "error": str(e)[:400]}
        _out.write(json.dumps(resp) + "\n")
        _out.flush()


if __name__ == "__main__":
    main()
