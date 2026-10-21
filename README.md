# StoryForge

React (CRA + craco) frontend and FastAPI + MongoDB backend. No third-party hosting platform is required.

## Run locally

Prerequisites: Python 3.11+, Node 18/20 + yarn 1.x, MongoDB, ffmpeg and poppler-utils (`pdfinfo`).

```bash
# 1. backend
cd backend
cp .env.example .env            # edit MONGO_URL / API keys
pip install -r requirements.txt
uvicorn server:app --reload --port 8001

# 2. frontend (new terminal)
cd frontend
cp .env.example .env
yarn install
yarn start                      # http://localhost:3000, /api is proxied to :8001
```

Uploaded PDFs are stored on local disk in `storage/` (override with `STORAGE_DIR`); generated media goes to `media/`.
Google sign-in is optional and only needed for the Admin Console (`GOOGLE_CLIENT_ID` in `backend/.env`).

## Roadmap — features adopted from OpenArt (analysis 2026-10-20)

OpenArt (openart.ai) is a general creative suite (100+ image/video models, Character Builder, Director, Smart Shot,
video editing, lip-sync, motion transfer). StoryForge's strength is automated, end-to-end story Shorts in Indian
languages. Features worth adopting, ranked by value for StoryForge:

| # | OpenArt feature | StoryForge version | Effort | Status |
|---|---|---|---|---|
| 1 | Character Builder / library | Per-account **character library**: approve a character once (portrait, bible text, head type) and reuse it in every story and series; the cast planner picks from it, repairs use its portrait | M | **done** — `/characters` page, Create → cast picker, "Save to library" on a story, portrait upload or GPU render; name/alias match pins bible text + portrait as studio reference (`services/character_library.py`) |
| 2 | Smart Shot (1 prompt → 3–5 cuts) | Each scene rendered as **2–3 shots** (wide / medium / close-up) so the edit cuts every 2–3 s; clips only on the key shot | M | **done** — render option `multishot` off/key/all at script time + Director "Smart Shot" per scene; narration cut on sentence boundaries, min 5 words/shot (`services/multishot.py`) |
| 3 | Director (chat, shot-by-shot) | Per-scene **"change this"** box: instruction-based masked edits of the scene image (+ re-voice / re-time) | M | **done** — Director panel per scene: shot, camera, SFX, lip-sync, motion reference, new motion take with direction, image edits, Smart Shot (`PATCH /stories/{id}/scenes/{i}`, regenerate kinds `motion`/`edit`) |
| 4 | Model choice + Arena | Per-scene **"try with"** local 14B / MiniMax / Kling side by side, pick one | S–M | later (needs fal credit) |
| 5 | Sound FX layer | Automatic **SFX** per scene from keywords (fire, thunder, wind, crowd, conch, bells), ducked under narration | S | **done** — 17 tags, writer-picked or keyword-matched, library sounds (admin upload) or procedural synth, sidechain-ducked (`services/sfx.py`, render option `sfx`) |
| 6 | Templates | **Templates** bundling pacing, captions, shot density, music, voice ("Devotional Short", "Kids Fable", "News Explainer", "Micro-drama") | S | **done** — 8 templates on Create (`services/templates.py`), recorded as `story.template` |
| 7 | Camera Angle Control | Per-scene **camera control** (wide / medium / close, push-in / pan / static, parallax strength) | S | **done** — 10 shot types (image prompt) + 11 camera moves (clip prompt; Ken Burns/parallax incl. tilt) (`services/shots.py`) |
| 8 | Video edits (inpaint, relight, background, swap) | Scene-image **background swap / relight / inpaint** through the masked-edit tool before animation | M | **done** — studio tool `studio_storyforge_repair_v002` modes edit/inpaint (FLUX.2 klein): relight ~3 min, inpaint ~2 min; character QC re-checks, old still kept as `.prev.png` |
| 9 | Voiceover with lip-sync | **Talking characters** with lip-sync for dialogue scenes (needs a local audio-driven model) | L | **done** — LatentSync 1.5 (8 GB; 1.6 needs 18 GB) post-pass on the animated clip, studio tool `studio_storyforge_lipsync_v001`; scenes without a human face keep the plain clip; +10 tokens/scene, refunded if not applied |
| 10 | Motion Sync / Motion Control | **Motion transfer** from a reference clip (dance, aarti, fight) with Wan2.2-Animate already in the studio | L | **done** — upload a ≤10 s driver video per scene; studio tool `studio_storyforge_motion_v001` (Wan2.2-Animate-2-14B low-VRAM worker, ~25 GPU-min); +25 tokens/scene, refunded on fallback |
| – | 3D Worlds, MCP/CLI, AE plugin, daily free credits | Low value for StoryForge's audience now | – | skipped |

Character consistency today: one character sheet per story, scene stills generated from a labelled cast board, vision
QC (literal descriptions + targeted head counts) and a remediation ladder (targeted head repair → contrasting re-render
with separate references → fresh composition). See `ops/` for audits and test reports.

## Built-in quality system (runs on every video, no human review run needed)
1. **Script gates** — native script (no Hinglish), real cast from the source, ≤1 lesson scene, distinct staged scene
   events (repetitive-visuals check), no repeated lines (also after Smart Shot), cast follows the prompt; fact-check
   with an enforced second correction pass.
2. **Per-scene direction** in every image / motion / edit prompt — exact figures with positions and each character's
   signature (head, skin, arms, per-hand objects, costume); multi-armed deities have fixed hand assignments.
3. **Character QC** on every still and clip — head types, figure count vs the scene's cast, arm counts; repair ladder
   (targeted head repair → contrasting re-render → fresh composition).
4. **Narration QC** — Whisper must hear the script; re-voice with another engine if not.
5. **Final video gate** (`services/video_qc.py`) — streams aligned, every clip's picture covers its narration, no frozen
   picture / black frames / long silences, loudness, duration, all scene QC passed, clip fallback rate, script quality,
   fact check. Fail → one **automatic repair** of the failing scenes, then the gate again; only what still fails goes
   to *needs rework* with the exact reasons.
6. **Monitoring** — health component `video_quality` (7-day gate pass rate; Telegram alert when it drops), render /
   auto-repair / ready messages, morning digest, and a **weekly self-test** (timer `storyforge-selftest`, Sun 01:30:
   full acceptance run through the live API, pass/fail table on Telegram, report in `ops/acceptance/`).
