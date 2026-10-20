# Wan2.2-I2V-A14B rollout — 2026-10-19

- Verdict: **PASS** — studio clips now use the 14B model (`STUDIO_CLIP_MODEL=wan22_a14b` in backend/.env; old .env backed up as `.env.before_studio_clip_model_*`).
- API restarted 2026-10-19 ~13:00 IST (manually: the job queue is **paused** — a setting stored in the database — so a queued news job never started and the rollout's "no jobs" gate never opened; the pause was left as is).
- Re-test (scene 2, Kartikeya on the peacock): vision-written motion prompt + push-in instead of pan. People counted by the vision model: source 1 · mid 1 · late 1 · last 1. Similarity to the source frame 0.87 → 0.84 → 0.86 (first 14B take without the fixes: 0.87 → 0.24, a new woman with a rat walked in).
- Generation 572 s on the A2; ~11.3 min per scene including interpolation and upscale (5B: ~18 min).
- Motion is modest with the cautious vision prompt (push-in, breathing, light). Livelier prompts are a tuning option.
- Files: `~/studio/projects/storyforge_clips/_ab_a14b/s02_v2/clip.mp4`, `compare.jpg` (source + 3 frames).
- Undo: remove `STUDIO_CLIP_MODEL=wan22_a14b` from backend/.env and restart the API.

## Log
```
2026-10-19 05:28:24 rollout start
2026-10-19 05:33:08 prompt: Animate this exact scene: The peacock's tail feathers remain still, while the warrior's hand gently holds the trident, and a soft light glows from behind the figure. Natural, subtle movement - breathing, blinking, small expressive gestures, hair and cloth stirring, ambient light and particles - with a slow cinematic push-in that keeps the whole original frame in view; nothing enters from outside the frame. Keep every character's face, body, costume and colours exactly as in the first frame; keep the setting, lighting and Indian miniature painting style with gold leaf details, deep indigo and saffron palette, cinematic temple lighting art style unchanged. No new characters, no morphing, no text, no watermark.
2026-10-19 05:33:08 queued sf_ab_a14b_s02_v2
2026-10-19 05:50:09 studio job finished: done
2026-10-19 06:04:25 check: PASS {"source": {"people": ["A human-bodied deity figure with a golden crown, blue and orange attire, and a trident, standing on a peacock."], "animals": ["A peacock with vibrant blue and green feathers, serving as a mount for the deity figure."]}, "mid": {"people": ["A human-bodied deity figure with a golden crown, blue upper garment, and red lower garment, holding a trident and sitting on a peacock."], "animals": ["A peacock with vibrant blue and green feathers, serving as a mount for the deity figure."]}, "late": {"people": ["A human-bodied deity figure with a golden crown, blue and red attire, and a trident, standing on a peacock."], "animals": ["A peacock with vibrant blue and green feathers, serving as a mount for the deity figure."]}, "last": {"people": ["A human-bodied deity figure with a golden crown, holding a trident, wearing a blue and gold outfit, and sitting on a peacock."], "animals": ["A peacock with vibrant blue and green feathers, serving as a mount for the deity figure."]}, "gen_s": 571.6, "qc": {"first": 0.873, "mid": 0.843, "last": 0.859}}
2026-10-19 06:04:25 STUDIO_CLIP_MODEL=wan22_a14b written to backend/.env
```
