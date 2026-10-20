# 30-second clip test, run 2 — Wan2.2-14B + character QC v2 + livelier motion

- Result: **needs_rework** — Character QC failed on scene 1, 3 after regeneration — fix before approving
- Video: `/home/siddhesh/apps/storyforge/backend/media/final/test30s00000000000000001.mp4` (32.3 s) · frames: `/home/siddhesh/apps/storyforge/ops/test30s_run2_frames.jpg`
- Story page: https://storyforge.driftquant.com/stories/test30s00000000000000001 (admin view)
- Total time: 131 min

## Character QC (scene images)
- Scene 1: FAIL after 1 regeneration(s) — animated frames: 2 figure(s) with a elephant head, but the character bible has 1 (Lord Ganesha) — a character got another character's head; animated frames: frame 1: 2 figure(s) with a elephant head or elephant features, but the character bible has 1 — a character got another character's head; animated frames: frame 2: 2 figure(s) with a elephant head or elephant features, but the character bible has 1 — a character got another character's head
- Scene 2: PASS
- Scene 3: FAIL after 1 regeneration(s) — animated frames: 2 figure(s) with a elephant head, but the character bible has 1 (Lord Ganesha) — a character got another character's head; animated frames: frame 1: 3 figure(s) with a elephant head or elephant features, but the character bible has 1 — a character got another character's head; animated frames: frame 2: 2 figure(s) with a elephant head or elephant features, but the character bible has 1 — a character got another character's head
- Scene 4: PASS

## Clips
- Scene 1: fallback · studio · takes 2 · character QC: 2 figure(s) with a elephant head, but the character bible has 1 (Lord Ganesha) — a character got another character's head; frame 1: 2 figure(s) with a elephant head or elephant features, but the character bible has 1 — a character got another character's head; frame 2: 2 figure(s) with a elephant head or elephant features, but the character bible has 1 — a character got another character's head · take 1: character QC 2 figure(s) with a elephant head, but the character bible has 1 (Lord Ganesha) — a character got another character's head; frame 1: 2 figure(s) with a elephant head or elephant fe
- Scene 2: animated · studio · takes 1 · character QC: ok
- Scene 3: fallback · studio · takes 2 · character QC: 2 figure(s) with a elephant head, but the character bible has 1 (Lord Ganesha) — a character got another character's head; frame 1: 3 figure(s) with a elephant head or elephant features, but the character bible has 1 — a character got another character's head; frame 2: 2 figure(s) with a elephant head or elephant features, but the character bible has 1 — a character got another character's head · take 1: character QC 2 figure(s) with a elephant head, but the character bible has 1 (Lord Ganesha) — a character got another character's head; frame 1: 3 figure(s) with a elephant head or elephant fe
- Scene 4: animated · studio · takes 1 · character QC: ok

## Log
```
2026-10-20 03:16:32 story test30s00000000000000001 queued as job 6ad68fb8677afeb01a55c28f (scenes [8, 9, 10, 11] of the original)
2026-10-20 03:16:32 queued · Queued (run 2)
2026-10-20 03:17:02 running · Scene 1: character QC failed — regenerating the image (1/2)
2026-10-20 03:21:32 running · Scene 3: character QC failed — regenerating the image (1/2)
2026-10-20 03:26:02 running · Clips 1/4 · Scene 1: reading the approved frame to plan its motion
2026-10-20 03:26:32 running · Clips 1/4 · Scene 1: queued on the studio GPU
2026-10-20 03:27:02 running · Clips 1/4 · Scene 1: animating on the studio GPU (0 of ~12 min)
2026-10-20 03:28:02 running · Clips 1/4 · Scene 1: animating on the studio GPU (1 of ~12 min)
2026-10-20 03:29:02 running · Clips 1/4 · Scene 1: animating on the studio GPU (2 of ~12 min)
2026-10-20 03:30:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (3 of ~12 min)
2026-10-20 03:31:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (4 of ~12 min)
2026-10-20 03:32:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (5 of ~12 min)
2026-10-20 03:33:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (6 of ~12 min)
2026-10-20 03:34:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (7 of ~12 min)
2026-10-20 03:35:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (8 of ~12 min)
2026-10-20 03:36:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (9 of ~12 min)
2026-10-20 03:37:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (10 of ~12 min)
2026-10-20 03:38:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (11 of ~12 min)
2026-10-20 03:42:33 running · Clips 1/4 · Scene 1: queued on the studio GPU
2026-10-20 03:43:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (0 of ~12 min)
2026-10-20 03:44:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (1 of ~12 min)
2026-10-20 03:45:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (2 of ~12 min)
2026-10-20 03:46:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (3 of ~12 min)
2026-10-20 03:47:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (4 of ~12 min)
2026-10-20 03:48:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (5 of ~12 min)
2026-10-20 03:49:03 running · Clips 1/4 · Scene 1: animating on the studio GPU (6 of ~12 min)
2026-10-20 03:50:04 running · Clips 1/4 · Scene 1: animating on the studio GPU (7 of ~12 min)
2026-10-20 03:51:04 running · Clips 1/4 · Scene 1: animating on the studio GPU (8 of ~12 min)
2026-10-20 03:52:04 running · Clips 1/4 · Scene 1: animating on the studio GPU (9 of ~12 min)
2026-10-20 03:53:04 running · Clips 1/4 · Scene 1: animating on the studio GPU (10 of ~12 min)
2026-10-20 03:54:04 running · Clips 1/4 · Scene 1: animating on the studio GPU (11 of ~12 min)
2026-10-20 03:58:04 running · Clips 2/4 · Scene 2: reading the approved frame to plan its motion
2026-10-20 03:58:34 running · Clips 2/4 · Scene 2: queued on the studio GPU
2026-10-20 03:59:04 running · Clips 2/4 · Scene 2: animating on the studio GPU (0 of ~12 min)
2026-10-20 04:00:04 running · Clips 2/4 · Scene 2: animating on the studio GPU (1 of ~12 min)
2026-10-20 04:01:04 running · Clips 2/4 · Scene 2: animating on the studio GPU (2 of ~12 min)
2026-10-20 04:02:04 running · Clips 2/4 · Scene 2: animating on the studio GPU (3 of ~12 min)
2026-10-20 04:03:04 running · Clips 2/4 · Scene 2: animating on the studio GPU (4 of ~12 min)
2026-10-20 04:04:04 running · Clips 2/4 · Scene 2: animating on the studio GPU (5 of ~12 min)
2026-10-20 04:05:04 running · Clips 2/4 · Scene 2: animating on the studio GPU (6 of ~12 min)
2026-10-20 04:06:04 running · Clips 2/4 · Scene 2: animating on the studio GPU (7 of ~12 min)
2026-10-20 04:07:04 running · Clips 2/4 · Scene 2: animating on the studio GPU (8 of ~12 min)
2026-10-20 04:08:04 running · Clips 2/4 · Scene 2: animating on the studio GPU (9 of ~12 min)
2026-10-20 04:09:04 running · Clips 2/4 · Scene 2: animating on the studio GPU (10 of ~12 min)
2026-10-20 04:10:05 running · Clips 2/4 · Scene 2: animating on the studio GPU (11 of ~12 min)
2026-10-20 04:13:05 running · Clips 3/4 · Scene 3: reading the approved frame to plan its motion
2026-10-20 04:13:35 running · Clips 3/4 · Scene 3: queued on the studio GPU
2026-10-20 04:14:05 running · Clips 3/4 · Scene 3: animating on the studio GPU (0 of ~12 min)
2026-10-20 04:15:05 running · Clips 3/4 · Scene 3: animating on the studio GPU (1 of ~12 min)
2026-10-20 04:16:05 running · Clips 3/4 · Scene 3: animating on the studio GPU (2 of ~12 min)
2026-10-20 04:17:05 running · Clips 3/4 · Scene 3: animating on the studio GPU (3 of ~12 min)
2026-10-20 04:18:05 running · Clips 3/4 · Scene 3: animating on the studio GPU (4 of ~12 min)
2026-10-20 04:19:05 running · Clips 3/4 · Scene 3: animating on the studio GPU (5 of ~12 min)
2026-10-20 04:20:05 running · Clips 3/4 · Scene 3: animating on the studio GPU (6 of ~12 min)
2026-10-20 04:21:05 running · Clips 3/4 · Scene 3: animating on the studio GPU (7 of ~12 min)
2026-10-20 04:22:05 running · Clips 3/4 · Scene 3: animating on the studio GPU (8 of ~12 min)
2026-10-20 04:23:05 running · Clips 3/4 · Scene 3: animating on the studio GPU (9 of ~12 min)
2026-10-20 04:24:05 running · Clips 3/4 · Scene 3: animating on the studio GPU (10 of ~12 min)
2026-10-20 04:25:05 running · Clips 3/4 · Scene 3: animating on the studio GPU (11 of ~12 min)
2026-10-20 04:28:05 running · Clips 3/4 · Scene 3: queued on the studio GPU
2026-10-20 04:28:35 running · Clips 3/4 · Scene 3: animating on the studio GPU (0 of ~12 min)
2026-10-20 04:29:35 running · Clips 3/4 · Scene 3: animating on the studio GPU (1 of ~12 min)
2026-10-20 04:30:36 running · Clips 3/4 · Scene 3: animating on the studio GPU (2 of ~12 min)
2026-10-20 04:31:36 running · Clips 3/4 · Scene 3: animating on the studio GPU (3 of ~12 min)
2026-10-20 04:32:36 running · Clips 3/4 · Scene 3: animating on the studio GPU (4 of ~12 min)
2026-10-20 04:33:36 running · Clips 3/4 · Scene 3: animating on the studio GPU (5 of ~12 min)
2026-10-20 04:34:36 running · Clips 3/4 · Scene 3: animating on the studio GPU (6 of ~12 min)
2026-10-20 04:35:36 running · Clips 3/4 · Scene 3: animating on the studio GPU (7 of ~12 min)
2026-10-20 04:36:36 running · Clips 3/4 · Scene 3: animating on the studio GPU (8 of ~12 min)
2026-10-20 04:37:36 running · Clips 3/4 · Scene 3: animating on the studio GPU (9 of ~12 min)
2026-10-20 04:38:36 running · Clips 3/4 · Scene 3: animating on the studio GPU (10 of ~12 min)
2026-10-20 04:39:36 running · Clips 3/4 · Scene 3: animating on the studio GPU (11 of ~12 min)
2026-10-20 04:42:36 running · Clips 4/4 · Scene 4: reading the approved frame to plan its motion
2026-10-20 04:43:06 running · Clips 4/4 · Scene 4: queued on the studio GPU
2026-10-20 04:43:36 running · Clips 4/4 · Scene 4: animating on the studio GPU (0 of ~12 min)
2026-10-20 04:44:36 running · Clips 4/4 · Scene 4: animating on the studio GPU (1 of ~12 min)
2026-10-20 04:45:36 running · Clips 4/4 · Scene 4: animating on the studio GPU (2 of ~12 min)
2026-10-20 04:46:36 running · Clips 4/4 · Scene 4: animating on the studio GPU (3 of ~12 min)
2026-10-20 04:47:36 running · Clips 4/4 · Scene 4: animating on the studio GPU (4 of ~12 min)
2026-10-20 04:48:36 running · Clips 4/4 · Scene 4: animating on the studio GPU (5 of ~12 min)
2026-10-20 04:49:36 running · Clips 4/4 · Scene 4: animating on the studio GPU (6 of ~12 min)
2026-10-20 04:50:36 running · Clips 4/4 · Scene 4: animating on the studio GPU (7 of ~12 min)
2026-10-20 04:51:37 running · Clips 4/4 · Scene 4: animating on the studio GPU (8 of ~12 min)
2026-10-20 04:52:37 running · Clips 4/4 · Scene 4: animating on the studio GPU (9 of ~12 min)
2026-10-20 04:53:37 running · Clips 4/4 · Scene 4: animating on the studio GPU (10 of ~12 min)
2026-10-20 04:54:37 running · Clips 4/4 · Scene 4: animating on the studio GPU (11 of ~12 min)
2026-10-20 04:57:07 running · Stitching
2026-10-20 04:57:37 running · QA & metadata
2026-10-20 05:27:38 done · Character QC failed on scene 1, 3 after regeneration — fix before approving
```
