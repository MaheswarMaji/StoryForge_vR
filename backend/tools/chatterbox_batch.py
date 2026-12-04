"""Chatterbox multilingual TTS for a whole video in one GPU session (run in ~/studio/runtime/envs/chatterbox-v007).

usage: python chatterbox_batch.py job.json
job.json = {"device": "cuda", "items": [{"text": "...", "out": "/abs/x.wav", "lang": "hi", "ref": "/abs/ref.wav"|null}]}
Prints one line per item: "OK <out> <seconds>" or "FAIL <out> <reason>". The model loads once; sentences are voiced
one at a time with a short pause between them (long inputs drift)."""
import json
import re
import sys
import time

import torch
import torchaudio


def sentences(text: str) -> list:
    parts = [p.strip() for p in re.split(r"(?<=[।!?.])\s+", text.strip()) if p.strip()]
    out = []
    for p in parts:  # very long sentences are split at commas (Chatterbox loses the thread past ~250 characters)
        while len(p) > 240 and "," in p[:240]:
            k = p[:240].rfind(",") + 1
            out.append(p[:k].strip())
            p = p[k:].strip()
        if p:
            out.append(p)
    return out or [text]


def main():
    job = json.load(open(sys.argv[1]))
    device = job.get("device") or ("cuda" if torch.cuda.is_available() else "cpu")
    if device == "cpu":
        torch.set_num_threads(int(job.get("threads") or 16))
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS
    t0 = time.time()
    model = ChatterboxMultilingualTTS.from_pretrained(device=device)
    print(f"LOADED {device} {time.time() - t0:.0f}s", flush=True)
    for it in job["items"]:
        try:
            kw = {"audio_prompt_path": it["ref"]} if it.get("ref") else {}
            wavs = []
            for s in sentences(it["text"]):
                wavs.append(model.generate(s, language_id=it.get("lang") or "hi", exaggeration=float(job.get("exaggeration", 0.55)),
                                           cfg_weight=float(job.get("cfg", 0.3)), **kw))
                wavs.append(torch.zeros(1, int(model.sr * 0.28)))
            audio = torch.cat(wavs[:-1], dim=1)
            torchaudio.save(it["out"], audio, model.sr)
            print(f"OK {it['out']} {audio.shape[1] / model.sr:.2f}", flush=True)
        except Exception as e:
            print(f"FAIL {it['out']} {type(e).__name__}: {str(e)[:200]}", flush=True)


if __name__ == "__main__":
    main()
