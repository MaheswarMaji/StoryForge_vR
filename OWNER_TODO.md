# StoryForge — owner to-do list

Things only you can do (dashboards, accounts, decisions). Tick them off as you go.

## Production paused for calibration (2026-10-23)
- [ ] **Resume production only when you say so.** Production is locked (`production_lock` in db.settings): no
  render, script or library job starts and the autopilot does nothing. Claude unlocks it when you approve the
  calibration results.
- [ ] **Decide the CPU share of the other apps' Ollama servers.** Four llama-servers outside StoryForge (ports
  11435, 11441, 11437, 11438 — running 1-16 days) use ~45 of the 64 cores; the load average reached 122. Every
  StoryForge model that touches the CPU then runs at 2-5 tokens/s (a script took 2 h per attempt). Options:
  pause/limit those apps while a video renders, cap their threads, or accept that StoryForge text runs only on
  the GPU (being calibrated now).
- [ ] **Gemini key is over quota** (429 "You exceeded your current quota") — the director/critic fall back to
  local models. Top up or raise the quota if you want Gemini back in the loop.
- [ ] **fal has no credit** — cloud clips fall back to the local GPU (owner decision 2026-10-22 stands).

## Daily upload (2026-10-26)
- [ ] **Approve each finished video** (status *Awaiting review* → Approve). Approved videos go to the channel
  automatically, one a day at **07:00 IST**, oldest approval first. Telegram tells you the link, an error, or that
  nothing was approved. Savitri and Yayati are rendering now (target: both ready for review by 27 Oct morning).
- [ ] **Kapila series (5 parts, imported 2026-10-26):** look at the new character portraits in the app's character
  library (Kardama Muni, Devahuti, Svayambhuva Manu, Shatarupa, Baby Kapila, Lord Kapila) before part 1 renders — all
  five parts reuse them. Then approve the parts in order; they upload one a day at 07:00.
- [ ] **Custom thumbnails fail with 403** on every upload (YouTube shows an auto-frame). The channel must be
  phone-verified for custom thumbnails: YouTube Studio → Settings → Channel → Feature eligibility.
- [ ] **Garuda was uploaded twice** on 25 Oct (`PMdQl1T0upk` and `QhIWpKdX0tg`) — delete one in YouTube Studio.

## Blocking / risky
- [ ] **Recreate the Caddyfile** at `/home/siddhesh/apps/storyforge/Caddyfile`. The running Caddy
  (port 18080) works from a config loaded before the file was deleted; any reboot or Caddy
  restart takes the site down. It must serve `frontend/build` and proxy `/api` → `127.0.0.1:8001`.
  (Claude can write it on request.)
- [ ] **Google Cloud Console → OAuth client** (the one behind `YOUTUBE_CLIENT_ID`): add the
  redirect URI `https://storyforge.driftquant.com/api/oauth/callback`.
- [ ] **Google OAuth consent screen**: while the app is in *Testing* mode, add each user's Google
  account as a test user (max 100), or publish the app and pass Google verification
  (YouTube upload is a sensitive scope). Until then other users can't link their channels.

## Payments
- [ ] **Razorpay dashboard → Webhooks**: add `https://storyforge.driftquant.com/api/payments/webhook`
  with the **same webhook secret as NyAI**, events `payment.captured`, `order.paid`,
  `payment.failed`. Without it, a payment where the user closes the tab mid-checkout is
  charged but not credited. (Alternative: ask Claude for a polling reconciler.)
- [ ] **Do a real ₹1 test recharge** from your account (gateway is LIVE) and confirm tokens arrive.
- [ ] Decide on **wallet coupon codes** (`WALLET_COUPONS` in `backend/.env`, currently empty).

## Access
- [ ] **Admin Console → Access control**: allow the accounts that should use the app
  (currently only the admin can sign in; 6 existing accounts are blocked).
- [ ] Each user who wants to publish: link **their own** YouTube channel (Integrations →
  Connect my YouTube channel) and **their own** Instagram Professional account
  (long-lived token + user ID).

## AI video clips (clip mode)
- [x] Clip pricing: per scene on top of the video price (see New features below).
- [ ] **Decide studio queue priority** for StoryForge clips vs Kapila work: `STUDIO_CLIP_PRIORITY` in
  `backend/.env` (default 2, same tier as most Kapila jobs; 1 = ahead of them).
- [ ] Optional quality step-up: `STUDIO_CLIP_RES=720` (704x1280, ~48 GPU-min per scene instead of ~20).
- [ ] Review the first real clip videos by eye — the clip QC is uncalibrated (QC_TIERS Tier 3), so your
  review is the acceptance step. Scenes that failed QC twice show as "slide fallback" in the story's clip panel.
- [ ] Note: a clip job stops an *idle* ComfyUI left running by image batches (the GPU queue needs an idle GPU).
  If you run ComfyUI by hand while StoryForge renders clips, set `STUDIO_CLIP_STOP_COMFY=false`.

## New features (2026-10-18)
- [x] Prices set in `backend/.env` (1 token = ₹1; change any value and restart the API):
  stock video 10 · AI slides 50 (25 with own keys) · language version 15 · parallax +10 · cloned voice +10 ·
  AI clip scene 20 (studio 480p) / 45 (studio 720p) / 5 (own Veo key), refunded if a scene falls back to a still.
- [x] Music library filled: 28 tracks, 4 per mood, by Kevin MacLeod (incompetech.com), CC BY 4.0, loudness-normalised.
  CC BY requires credit, so the credit line is added to the video description automatically.
  **Keep that line in descriptions when you edit them before publishing.** Replace or add tracks in Admin → Music library.
- [x] Pixabay key added (`PIXABAY_API_KEY`); stock mode searches Pexels + Pixabay.
- [x] Edge neural voices kept, opt-in per story, with automatic fallback to the local voices. Kill switch:
  `EDGE_TTS_ENABLED=false` in `backend/.env` (hides them and narrates locally).
- [x] Voice cloning: the consent checkbox + recorded statement is the policy.
- [ ] Spot-check a few **translated language versions** before publishing. The local model mistranslated
  one place name in testing (Kailash → Kashi); the script can be edited before rendering.

## Clip model rollout (2026-10-19)
- [ ] Watch the 30 s test video, run 2: `ops/test30s_run2_report.md`.
- [ ] Review the 14B clip-model rollout (PASS, live): `ops/rollout_a14b_report.md` and `~/studio/projects/storyforge_clips/_ab_a14b/s02_v2/compare.jpg`.
- [x] Job queue resumed 2026-10-19 (it had been paused; the waiting news fetch ran).

## Operations (2026-10-20)
- [x] Core split applied 2026-10-20: shared Ollama (NyAI + StoryForge + studio) pinned to cores 0-29; RLKB's own numactl layout untouched (`ops/cpu_allocation_20261020.md`, rollback inside).
- [ ] RLKB: Google prepaid credit for the Gemini worker is used up (RLKB health amber) — top up if you want that pass to continue.
- [x] Health monitoring live: checks every 5 min, Telegram when red 30 min, digest 08:05 IST (Admin → System health).

## Repo
- [ ] Merge branch `wallet-access-social-accounts` into `main` if you keep committing to main:
  `git checkout main && git merge --ff-only wallet-access-social-accounts`.
- [ ] Clean up leftover backups when happy: `backend/*.before_*`, `routes.py.broken.*`,
  `frontend/build.before_*` (incl. `build.before_clips`, `build.before_features`, `build.before_prices`), `backend/.env.before_*` (incl. `.env.before_pricing`; these hold secrets — keep or delete, don't commit).
- [ ] Optional: install `pytest-asyncio` in the storyforge env; most existing tests also need
  `REACT_APP_BACKEND_URL` and a test session because `AUTH_REQUIRED=true`.

_Last updated: 2026-10-18_

## OpenArt-derived features (2026-10-20)
- [ ] **Character Library** (menu → Character Library): add your recurring deities/heroes once (description +
      generated or uploaded portrait). Stories that name them reuse that look automatically.
- [ ] Prices for the new GPU extras (in `backend/.env`, tokens per scene): `VIDEO_COST_MOTION_TRANSFER_EXTRA=25`,
      `VIDEO_COST_LIPSYNC_EXTRA=10`. Both are refunded when the feature could not be applied.
- [ ] Optional: upload real recorded sound effects (Admin API `POST /api/admin/sfx`, tag + licence) — until then
      SFX are synthesised (fine for wind/fire/rumble/rain, basic for bells/conch/crowd).
- [ ] Smart Shot (`multishot`) is OFF by default: turn it on per story ("key" = hook/twist/climax/action scenes) —
      it increases the number of stills/clips and therefore GPU time and clip tokens.
- [ ] Read the Dhundhumar end-to-end review: `ops/e2e_dhundhumar_report.md` (script-stage fixes applied).
- [ ] **Freesound API key** (free, freesound.org/apiv2/apply) → add `FREESOUND_API_KEY=...` to `backend/.env`, then
      re-run the sound collector (`systemctl --user start sf-sfx-collect` again, or ask me) — fills rare tags
      (conch, peacock, elephant, temple bells…) far better than Wikimedia Commons alone.
- [x] **Telegram: open @StoryForge_admn_bot and press Start** (done 2026-10-20) — until then StoryForge alerts still arrive via the RLKB
      bot (automatic fallback). After Start they come from the StoryForge bot with no further change.
