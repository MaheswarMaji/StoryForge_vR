# Handoff — 2026-11-22, wrapped up ~13:15 real IST (server clock says ~18:40; it is ~5 h 25 min ahead)

## Owner instructions in force
- Audits: free Gemini keys. Paid key (`GEMINI_API_KEY_Paid`): images only. Cheapest model that keeps quality.
- Monthly cap ₹450. ₹185.16 used (5 early audits + 75 images).
- Wanted next: Gemini paid for portraits + hardest scenes + repairs, the rest local, **₹50 per video including repairs**.
- "Everything else remain same in pipeline including changes made for voice & other things. Be careful."
- The owner approves every video. Never approve or upload for them.

## NOT DONE: hybrid images / ₹50 per video
Not live and not enforced. No automatic path can spend the paid key. Draft: `storage/draft_paid_images_20261122/`
(`paid_images.py` → backend/services/, `hooks.patch`). It was reverted; the code matched the snapshot afterwards.
Before enabling:
1. `test_auto_repair_redraws_fresh_without_the_failed_picture` fails with the hooks (it asserts the literal
   `studio_repair.scene(aid, index, refs, _repair_prompts` in regenerate_segment). Fix without weakening the test.
2. Write the money tests: both caps, concurrency, resume without paying twice, refusal, timeout, switch off = no call.
3. Exclude teasers (`teaser_of`), language versions (`source_story_id`), stock mode, test stories. The weekly selftest
   creates a real mythology story titled "Acceptance — …" and would spend ₹50 a week.
4. `_clean()`: replace the key BEFORE truncating to 300 chars, else part of a key can reach the log.
5. Add `story` to old ledger rows (today's spend counts toward each video's ₹50); make tools/paid_repair.py use the
   same service (today it has only the monthly cap).
6. The studio batch still draws the hard scenes locally (wasted GPU) unless they are left out of its request.
7. One live image, then one pilot video, before switching on for everything. Needs an API restart.

## Videos
- **Mandhata** 6af525a1f1e8b11070412c13: the only one checked end to end (every scene's frame, narration, gate,
  source). In review. Missed 13:05 because not approved. Once approved it goes at the next timer (~13:05 real IST).
  The story page's Publish button uses the story owner's account, NOT daily_publish's publisher: check before using it.
- **Vishwamitra, Neelkanth**: stills integrated, gate passed, final file NOT checked (pictures, ghosts, audio).
- **Vishala**: stills in, still fails on sermon + virality. Its camera-motion scenes 28,33,34,37,48,49 may carry ghosts
  from the depth bug; re-render NOT queued.
- **Queued / running** (`show_jobs.py`): Agastya, Usha, Vasuki, Mongoose, Pramati, Satrujit, Indra, Weeping Tree redo;
  renders Dhruva, Revati, Prahlad, Saubhari. None of them has been checked.
- **No verified source**: Weeping Tree (invented), Pramati, Satrujit, Vishala, Indra. Owner decision open: moral pool.
  Vishwamitra, Vasuki, Neelkanth, Mongoose are known episodes but have no `topic_verified` recorded.
- Mongoose is already on YouTube; the repaired copy cannot replace it.
- Ages of India pilot 6b01c8a68439340d73dbc631: FAILED on POLL_TIMEOUT, not re-queued.

## Gate blind spots — a 95/100 is not proof
- **Replaced stills are not blocked by QC**: apply_stills uses the director path (frame_gate repair=False), which
  always records ok=True and only lists issues as advisory. Look at the frames yourself.
- Nothing checks what sound effects contain, or that a topic is scriptural.
- Gemini's audit missed duplicates and wrong ages; its prompt now asks about age (not yet re-run).

## Changed today and live (uncommitted)
| file | change | effect on other videos |
|---|---|---|
| services/studio_local.py | stale PID no longer reads as a live stills worker | GPU gets released |
| services/autopilot.py | re-script clears age_states | future re-scripts |
| services/life_stages.py, cast_design.py | grown-up cue; "young X" of a child is not 19; reads "5-year-old" | changes age plans (6 stories in scan) and any age-based logic |
| pipeline.py, tasks.py | apply_stills: one job per video, optional camera motion | only jobs that carry `stills` |
| tools/parallax.py | depth map recomputed when the picture changed | all camera-motion renders |
| tools/sfx_collect.py | stricter title filter | future collection |
| media/sfx_library | 9 files moved to storage/sfx_quarantine_20261122 | chanting + war_cry now have no library sound |
| tools/paid_repair.py, free_audit.py | new manual tools | none |
DB: Mandhata adult stage; Saubhari's King Mandhata recast; stale age plans cleared on Dhruva/Revati/Prahlad; job
priorities changed. API restarted 4 times (interrupted renders were re-queued). Voice files: untouched.
Originals: `storage/code_before_paid_images_20261122/originals_before_todays_fixes/`.
Video backups: `storage/repair_backup_20261122/<story id>/`.

## Audio audit unfinished
- The full-library speech scan was stopped while still in `_downloads/`; **the playable library was not scanned**.
  Script: ops/audio_audit_20261122/scan_speech.py (env ~/studio/runtime/envs/asr-v001). Singing escapes it: read titles.
- Suspect titles still in use: dog/voice-test-error, crowd/restaurant-ambience, bells/old-school-bell,
  riser/phonk-riser, laughter/different-types-of-laughter, birds/…with-cars-in-the-background.
- Published videos: ops/audio_audit_20261122/published_timestamps.md (60 spots, 15 videos). It predates the French
  war-cry find, so that chant is NOT in the list.
- The depth-cache bug predates today: earlier repaired videos, published ones included, may show ghost outlines.
