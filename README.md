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
| 1 | Character Builder / library | Per-account **character library**: approve a character once (portrait, bible text, head type) and reuse it in every story and series; the cast planner picks from it, repairs use its portrait | M | planned |
| 2 | Smart Shot (1 prompt → 3–5 cuts) | Each scene rendered as **2–3 shots** (wide / medium / close-up) so the edit cuts every 2–3 s; clips only on the key shot | M | planned |
| 3 | Director (chat, shot-by-shot) | Per-scene **"change this"** box: instruction-based masked edits of the scene image (+ re-voice / re-time) | M | planned |
| 4 | Model choice + Arena | Per-scene **"try with"** local 14B / MiniMax / Kling side by side, pick one | S–M | later (needs fal credit) |
| 5 | Sound FX layer | Automatic **SFX** per scene from keywords (fire, thunder, wind, crowd, conch, bells), ducked under narration | S | planned |
| 6 | Templates | **Templates** bundling pacing, captions, shot density, music, voice ("Devotional Short", "Kids Fable", "News Explainer", "Micro-drama") | S | planned |
| 7 | Camera Angle Control | Per-scene **camera control** (wide / medium / close, push-in / pan / static, parallax strength) | S | planned |
| 8 | Video edits (inpaint, relight, background, swap) | Scene-image **background swap / relight / inpaint** through the masked-edit tool before animation | M | planned |
| 9 | Voiceover with lip-sync | **Talking characters** with lip-sync for dialogue scenes (needs a local audio-driven model) | L | planned |
| 10 | Motion Sync / Motion Control | **Motion transfer** from a reference clip (dance, aarti, fight) with Wan2.2-Animate already in the studio | L | planned |
| – | 3D Worlds, MCP/CLI, AE plugin, daily free credits | Low value for StoryForge's audience now | – | skipped |

Character consistency today: one character sheet per story, scene stills generated from a labelled cast board, vision
QC (literal descriptions + targeted head counts) and a remediation ladder (targeted head repair → contrasting re-render
with separate references → fresh composition). See `ops/` for audits and test reports.
