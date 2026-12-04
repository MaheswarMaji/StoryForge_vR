# StoryForge — owner to-do list

Things only you can do (dashboards, accounts, decisions). Tick them off as you go.

## Bhagwat book stories only (2026-12-04)
- [x] Rejected: Pramati, Satrujit. Held (not Bhagwat): Ganesha & Moon (render stopped), Half-Golden Mongoose,
  Vishala, Indra, Agastya. Nothing is deleted.
- [x] Earlier Bhagwat videos **wait for their place in the book** (`book_slot`) and are released automatically when the
  book reaches it: Kapila part 4 (3.28), Devahuti/Kapila part 5 (3.33), Saubhari (9.6), Handful of Grain (10.11),
  Arjuna's Vow (10.89). The book's own stories for those episodes (Skandha 3.21–33, Saubhari 9.6–7) are marked covered,
  so each episode is made once. Handful of Grain (10.11) may overlap the book's "Krishna's Childhood Play".
- [x] Prahlad, Revati, Yayati, Jambavan: held; the book's own versions are made in order instead.
- [x] Every book Short/video names its place in the scripture: the title ends "| स्कन्ध 1 · अध्याय 10–11", the
  description opens "📖 श्रीमद्भागवत महापुराण · प्रथम स्कन्ध · अध्याय 10–11", the narrator says it in scene 1 or 2, and
  the closing card shows it.
- [x] Shorts and videos each have their own scripting slots (2 Shorts + 1 video at a time). The video track starts at
  the Bhāgavata Māhātmya.

## Auto upload + paid text fallback (2026-12-04)
- [x] **Auto-upload is on** (`daily_publish.auto_approve`): a Short/video whose final quality gate passed on its current
  final file is approved by the upload run itself (Telegram "✅ Auto-approved"). Runs at **07:05 and 13:05 real IST**
  (server clock is 5 h 25 min fast: 12:30/18:30 server time): up to 2 Shorts + 1 video a day.
- [x] Shorts and videos are produced **in parallel** (owner, same day: 2 Shorts + 1 video a day). Up to 5 Shorts and 3
  videos are in production; Shorts render first. Auto-approve covers **Bhagwat stories only**. Pramati, Satrujit and the
  other unsourced videos still wait for your decision.
- [x] Paid Gemini key = **fallback for script WRITING only** once the free keys are used up. It has its own ledger
  `storage/gemini_paid/text_ledger.json` with ceilings of ₹25/day and ₹250/month (`GEMINI_PAID_TEXT_DAY_INR` /
  `_MONTH_INR`). Image generation and repair on the paid key are unchanged (own ledger, ₹475 cap; Dec so far ₹103.11).
  Measured: ~₹0.2 per cast plan, ~₹1.3 per script call.
- [ ] The key's actual remaining balance is only visible in Google AI Studio → Billing (the API key cannot read it).
  Both ledgers draw on that one balance — top it up before it runs dry, or paid images stop too.
- [ ] fal.ai (cloud clips) has been out of balance every day since 2026-10-22; all clips are made on the local GPU.

## Bhagwat Shorts + videos, 1 of each daily (2026-12-04)
- [x] All 251 extracted Bhagwat stories sorted with Gemini (`ops/bhagwat_20261204/classify.py`, saved on each story as
  `bhagwat_plan`): **60 Shorts** (9:16, ≤3 min, median 2.5 min), **161 videos** (16:9, ≤10 min, median 6 min) and
  **30 teaching passages**, which are kept but not produced. Each plan lists the key events through the ending; the
  script must tell all of them.
- [x] The autopilot runs two tracks in book order (Shorts / videos), up to 3 stories in progress each, 2 book scripts at
  a time. Old invented topics are no longer rewritten.
- [x] The script writer and fact check now read the story's WHOLE book pages (before: only the first 8,000 / 14,000
  characters, so long episodes lost their endings).
- [x] Narration at 1.2× (channel voice_speed 1.2; the per-video voice cast now honours it). Scenes are planned at ~8.3 s,
  and the scene limit was raised 60 → 72, so a 10-min video still fits.
- [x] Daily upload: 1 Short + 1 video (`daily_publish.per_format`), still only after **your approval**. Weekly cap for this
  channel raised 5 → 14. Ages of India unchanged.
- [x] CPU Shorts cut from finished videos: **on hold** (`shorts_cut` and `full_story_shorts` disabled).
- [x] Goal: 1k subscribers before YouTube's policy change → **Shorts first**. Up to 2 Shorts + 1 video a day; Shorts keep
  5 in progress (videos 3) and render ahead of videos. Uploads run at 12:30 and 18:30 IST (at most 1 Short + 1 video
  per run, 2 Shorts / 1 video per day). Weekly cap for this channel 21.
- [ ] Approve finished Shorts/videos in the review page — nothing uploads without approval. **Approval is now the daily
  bottleneck**: two runs a day only upload what you approved before them.
- [ ] Story detection is at part 195/231 of the book; when it finishes, run `classify.py` again (it only plans new stories).

## GPU one-off + asset loop (2026-12-04, "As proposed" / "only for this time")
- [x] **One-off until 2026-12-05 13:16 IST:** a video's text checks (fact check, storyline, asset matching…) run on
  gemma3:12b on the GPU instead of gemma3:27b on the shared CPU. On the GPU one check took 65 s; the same kind of check
  took 6.5 h on the CPU. Script writing stays off the GPU. The switch turns itself off at that time and the GPU goes back
  to drawing only. To extend it, change `until` in db.settings `gpu_text`; to end it now, delete that record.
- [x] Asset library: each batch's look-alike check re-measured every portrait in the library on the CPU, because nothing
  was saved between runs. That took 25–90 min while the GPU sat idle. Measurements are now saved on disk, the next batch
  is submitted before the last one is filed, and batches are 12 images when no video is rendering.

## Bhagwat-only production (2026-12-04)
- [x] The autopilot now makes the Shrimad Bhagwat book's extracted stories, one at a time, in book order (Māhātmya,
  then Skandha 1 → 12). Stories the channel already made are skipped by the duplicate check. Inventing new topics is
  **paused, not removed**: to switch back, clear `book_id` in db.settings `autopilot`.
- [x] 26 non-Bhagwat autopilot stories held (marked `held_not_bhagwat`, nothing deleted), plus the queued Andhaka
  render, which was cancelled. The Bhagwat-sourced scripts stay in the queue: Devahuti, Saubhari, Jambavan, Arjuna's
  Vow, Handful of Grain. The 2 renders already running (Crushing of Pride, Ganesha & Moon) finish as normal.
- [ ] **qualifAI paused** (13:05 IST): its worker services and timers are stopped. Its website, API, tunnels and the
  Telegram companion are still up. The timers remain enabled, so a reboot restarts them. To resume, run
  `systemctl --user start` on the qualifai-* timers (educator-auto, premium-gen, solutions, classroom-factory,
  classroom-publish, scraper, notices) and on the services bank-worker, pdf-classify, pdf-qc, pdf-repair,
  premium-verify and source-review.

## Render stalls fixed (2026-12-04)
- [ ] **Decide: fact check / storyline on the idle GPU?** gemma3:27b (17 GB) does not fit the 15 GB A2, so once
  Gemini's free quota is used up these checks run on the shared CPU (one took 57 min). Options: keep as is; or run them on
  gemma3:12b on the GPU when it is free (~5x faster, weaker judge); or a paid Gemini key for checks only.
- [ ] Watch the 15 re-queued stories (set aside as "Stalled twice" by CPU contention): they render one at a time from
  cache, oldest first. The Bhagwat book reader now pauses while any render runs.

## Book OCR fix (2026-11-28)
- [ ] **Restart the API when no render is running** (`systemctl --user restart storyforge-api`). Until then uploads
  still fail on the old code (tesseract was never installed; it now lives in its own conda env `storyforge-ocr`).
- [ ] Then press **Re-OCR** on `arthved-part-1.pdf` (470 pages). Don't re-OCR `bhagwat-puran.pdf`: its OCR text is
  already stored, and stories for pages 1–200 are being extracted by `storyforge-bhagwat-seg200` (started 03:45 IST
  2026-11-28, ~9 h, log `~/logs/storyforge-bhagwat-seg200.log`). No scripts are queued by it — pick stories in the
  Library and generate scripts **after** the API restart (the old code would write them without the source identity).
  Re-running `ops/bhagwat_20261128/segment_first_pages.py <pages.json> <last page>` continues from where it stopped.
- [x] Story detection now reads the whole book in parts (resumable across restarts, no duplicate stories). Scripts are
  queued automatically for the first 12 stories only; the rest wait as drafts in the Library for you to choose.
  Expect the Bhagwat Puran to take ~1–2 days to read in the background (~12 min per 6 pages on the shared CPU model);
  stories appear in the Library as they are found. Avoid "Generate Scripts (All Drafts)" on it — it scripts every draft.

## Wrap-up 2026-11-22 (details: ops/handoff_20261122/HANDOFF.md)
- [ ] **Approve Mandhata** after watching it with sound; it then uploads at the next timer (~13:05 real IST).
- [ ] Don't approve any other repaired video until its final file has been checked.
- [ ] Decide: Weeping Tree, Pramati, Satrujit, Vishala, Indra (no verified source) → moral pool?
- [ ] Listen to the published spots in ops/audio_audit_20261122/published_timestamps.md and trim what is audible.
- [ ] Say when to finish the ₹50-per-video hybrid image feature (drafted, not live) and whether to commit today's fixes.
- [ ] Say when to re-queue the Ages of India pilot (failed on the GPU timeout).

## Sign-in and server clock (found 2026-11-22)
- [ ] **Google `origin_mismatch`:** open exactly https://storyforge.driftquant.com/login (http is a different origin).
  If it still fails on https: Google Cloud project number 440967059495 → Google Auth Platform → Clients →
  `440967059495-6qa9s9als5tdb38ted29kgs9a6mf4b4q` → Authorized JavaScript origins →
  add `https://storyforge.driftquant.com`.
- [ ] **Force HTTPS:** Cloudflare → driftquant.com → SSL/TLS → Edge Certificates → Always Use HTTPS. This applies to
  every driftquant.com host. The site currently answers on http without a redirect.
- [ ] **Review videos with the admin login** (`user_ed1e654ced34`). `user_2efec598d1b1` is a normal user, owns no
  stories and cannot see them.
- [ ] **Server clock is ~5 h 25 min ahead** of Google and Cloudflare time, and chrony reaches no time source. Timers fire
  early (18:30 upload ≈ 13:05 real IST; the pilot's 13:45 hold ≈ 08:20 real IST, before the 13:30 quota reset).
  Needs root: restore NTP (UDP 123) or set the time, in a window with no render running. Only after that, lower
  `GOOGLE_CLOCK_SKEW_SECONDS` from 21600 to 10 and restart the API; lowering it first breaks every sign-in.

## Channel growth changes (2026-11-21)
- [x] Removed the dead Gemini key from the admin vault with owner approval. Admin-owned jobs use the configured Gemini keys.
- [ ] Review the Vijayanagara pilot once it renders (the 22 November job failed on a GPU timeout; needs re-queuing).
- [x] Narrator voices chosen (Hindi rotation: Charon, Algenib, Gacrux, Orus, Sadaltager, Sulafat, Chatterbox, XTTS;
  English: Charon Indian-accent and Sadaltager). Characters get their own gender-matched voices automatically.
- [x] YouTube Analytics API enabled (stats now include % viewed, watch time, subscribers per video).
- [x] "Ages of India" YouTube channel created: https://www.youtube.com/@TheAgesOfIndia (2026-11-21).
- [x] OAuth client of Google Cloud project `the-ages-of-india` saved on the admin login (2026-11-21).
- [ ] **In project `the-ages-of-india`** (console.cloud.google.com): APIs & Services → Library → enable **YouTube Data
  API v3** and **YouTube Analytics API**; OAuth consent screen → add your Google account as a **test user**.
- [ ] **Connect @TheAgesOfIndia:** log in to StoryForge as the **admin account** (`user_ed1e654ced34`) → Settings →
  Integrations → Connect YouTube → choose **The Ages of India** in Google's channel picker.
- [ ] **Second audio track (Hindi dub on English videos / English on Hindi):** YouTube's upload API cannot add audio
  tracks — it is done in YouTube Studio → video → Languages → Add audio track (only channels YouTube has given that
  feature). Subtitles in both languages are uploaded automatically instead.
- [x] **Install the hourly channel-learning timer** (installed 2026-11-21) (the stats job was started by the autopilot tick and killed with it,
  so stats stopped on 11-19 / 11-20). Run once:
  `cp ~/apps/storyforge/ops/systemd/storyforge-channel.{service,timer} ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now storyforge-channel.timer`
- [x] **Restart the API** (done 2026-11-21; voice rotation, Shorts and subtitles switched on) (new Shorts jobs, thumbnails, no hook band, 60 % clips). Then
  Shorts are switched on (`db.settings shorts_cut.enabled`).
- [x] **History channel plan:** decided (Ages of India, Charon + Sadaltager, 50/50 GPU, Hindi+English subtitles, first 10 as planned). Earlier text: decide the five points at the end of the plan page (name, narrator, GPU split, Hindi
  audio track, first 10 episodes). Nothing is built before that.

## Gemini repair is live — connect Google Drive (2026-11-21)
Gemini Flash now reviews the flagged scenes of a failed video during the automatic repair and gives corrected scene
descriptions that the local redraw uses. It already works without Drive; the Drive upload just adds the video link.
- [x] Dedicated Drive OAuth client (project `gen-lang-client-0431406659`) installed 2026-11-21; Google accepts its
  redirect URI. In that project make sure: *APIs & Services → Library* → **Google Drive API** enabled, and under
  *OAuth consent screen* your Google account is a **test user** (or the app is published).
- [ ] **Connect Drive while logged in as the admin account that owns the autopilot videos** (`user_ed1e654ced34`):
  Settings → *Google Drive for Gemini Repair* → Connect my Google Drive → Allow. While the OAuth app is in
  "Testing" mode the login expires after 7 days (same as YouTube below).
- [ ] **Optional, costs money:** Gemini *image* models (to edit the faulty still directly) and Gemini *omni* video
  have **0 free-tier quota** on all your keys (measured 2026-11-21). A billed key in `GEMINI_API_KEY…` turns on the
  direct still edit automatically; nothing else changes.
- [x] **Removed dead keys** `GEMINI_API_KEY_4` and `GEMINI_API_KEY_5` from backend/.env (2026-11-21).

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

## Channel learning needs YouTube Analytics (2026-11-12)
- [ ] **Enable the YouTube Analytics API** (2 minutes): Google Cloud Console → project of client `293371564900-…` →
  *APIs & Services → Library* → search **"YouTube Analytics API"** → **Enable**
  (direct link: https://console.developers.google.com/apis/api/youtubeanalytics.googleapis.com/overview?project=293371564900).
  No reconnect needed — the login already has the analytics permission. Until then the channel learns from views,
  likes and comments only; with it, also from watch time, % viewed, the scene where viewers leave, and subscribers
  gained per video.

## YouTube login expired — uploads failing (2026-11-08) ⚠ URGENT
- [ ] **Reconnect YouTube now:** StoryForge → **Social** page → Connect YouTube → sign in with the account that owns
  *GD_Shrimad_Bhagwat_Katha* → Allow. Every upload since ~1 Nov failed with Google's `invalid_grant: Token has been
  expired or revoked` (your 5 tries on 7 Nov 19:38-20:07 too). Princess Manivati is approved and goes up at the next
  07:00 run once you reconnect (or publish it from the app right after).
- [ ] **Stop it from expiring every week:** Google Cloud Console → *APIs & Services → OAuth consent screen* (project of
  client `293371564900-…`) → **Publishing status: Publish app** ("In production"). In "Testing" mode Google expires
  the login after 7 days (connected 25 Oct → dead ~1 Nov). An unverified app in production still works for your own
  account (you see a warning screen once when connecting); reconnect once after switching.
  Privacy policy URL (live 2026-11-08, public): **https://gokuldham-agro.in/storyforge/privacy** — on the OAuth consent
  screen also add **gokuldham-agro.in** under *Authorized domains*.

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
      Also feeds the cartoon shorts' background ambience (2026-11-27: Indian bazaar, crows, crickets, wedding
      crowd/shehnai/dhol): re-run `ops/toonstudio/tools/ambience_collect.py` after adding the key.
- [ ] **Review the cartoon round 2 + sticktoons pilot** (2026-11-27) on https://claude.ai/artifact/HRFH41FgsJrxgXVwxXE4bD:
      Patang Chor v2, Wedding Safa v2 (toonstudio) and "गड्ढा दर्शन" (new CPU-only sticktoons pipeline, ₹11.49).
      For sticktoons, say whether free-tier Gemini TTS for the dialogue voices is fine (₹0; the paid key is used only for images),
      and send story premises or recurring characters for the next episodes.
- [x] **Telegram: open @StoryForge_admn_bot and press Start** (done 2026-10-20) — until then StoryForge alerts still arrive via the RLKB
      bot (automatic fallback). After Start they come from the StoryForge bot with no further change.
