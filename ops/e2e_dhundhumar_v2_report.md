# End-to-end test v2 — Dhundhumar after the review fixes (painterly cinematic, synced motion, Devanagari)

- Story `6ad75f41efa47e07de095f3e` · result **needs_rework** — Character QC failed on scene 6 after regeneration — fix before approving
- Total 317.6 min · 8 scenes · video 70.5 s · music Enchanted Journey
- QA score 6 · viral 75 · fact-check ok False
- Video `/home/siddhesh/apps/storyforge/backend/media/final/6ad75f41efa47e07de095f3e.mp4` · frames `ops/e2e_dhundhumar_v2_frames.jpg` · scene stills `ops/e2e_dhundhumar_v2_scenes.jpg` · data `ops/e2e_dhundhumar_v2_data.json`

## Scenes
- 1: QC PASS (regen 0) · clip animated (takes 1) · क्या आप जानते हैं कि एक दिन में एक ही समय पर पृथ्वी को आग और धुएं से भ
- 2: QC PASS (regen 0) · clip animated (takes 1) · एक समय की बात है, जब ऋषि उत्तंक ने उज्जलका के मरुस्थल के पास अपना आश्र
- 3: QC PASS (regen 0) · clip animated (takes 2) · एक दिन, उत्तंक ने एक दानव धुंधु के बारे में सुना, जो उज्जलका के मरुस्थ
- 4: QC PASS (regen 0) · clip animated (takes 1) · ऋषि उत्तंक ने अपने राजा किंग कुवलाश्व को धुंधु के बारे में बताया और उन
- 5: QC PASS (regen 0) · clip animated (takes 1) · कुवलाश्व ने धुंधु को मारा और पृथ्वी को आग और धुएं से मुक्ति मिली।
- 6: QC FAIL (regen 0) · clip fallback (takes 2) · कुवलाश्व को धुंधुमार के नाम से सम्मानित किया गया और उन्हें एक भव्य राज
- 7: QC PASS (regen 0) · clip animated (takes 1) · धुंधुमार की कहानी हमें सिखाती है कि साहस और दिव्य कृपा से छुपे हुए बुर
- 8: QC PASS (regen 0) · clip animated (takes 1) · धुंधुमार की कहानी हमें सिखाती है कि साहस और दिव्य कृपा से छुपे हुए बुर

## Log
```
2026-10-20 18:02:01 created story 6ad75f41efa47e07de095f3e via POST /api/stories/create (script job 6ad75f41efa47e07de095f3f)
2026-10-20 18:02:01 script: draft · draft
2026-10-20 18:02:21 script: scripting · Writing script
2026-10-20 18:05:22 script: script_ready · Script ready
2026-10-20 18:05:22 script stage finished: done  (3.3 min)
2026-10-20 18:05:22 produce: rendering · Queued
2026-10-20 18:05:42 produce: rendering · Fact check & edit
2026-10-20 18:09:42 produce: rendering · Character sheet
2026-10-20 18:39:24 produce: rendering · Clips 1/8 · Scene 1: reading the approved frame to plan its motion
2026-10-20 18:39:44 produce: rendering · Clips 1/8 · Scene 1: queued on the studio GPU
2026-10-20 18:40:04 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (0 of ~12 min)
2026-10-20 18:41:04 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (1 of ~12 min)
2026-10-20 18:42:04 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (2 of ~12 min)
2026-10-20 18:43:04 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (3 of ~12 min)
2026-10-20 18:44:04 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (4 of ~12 min)
2026-10-20 18:45:04 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (5 of ~12 min)
2026-10-20 18:46:04 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (6 of ~12 min)
2026-10-20 18:47:04 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (7 of ~12 min)
2026-10-20 18:48:04 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (8 of ~12 min)
2026-10-20 18:49:04 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (9 of ~12 min)
2026-10-20 18:50:04 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (10 of ~12 min)
2026-10-20 18:51:04 produce: rendering · Clips 1/8 · Scene 1: motion part 2/2 continues from the last frame
2026-10-20 18:53:05 produce: rendering · Clips 1/8 · Scene 1: queued on the studio GPU (1 job(s) ahead)
2026-10-20 18:54:05 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (0 of ~12 min)
2026-10-20 18:55:05 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (1 of ~12 min)
2026-10-20 18:56:05 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (2 of ~12 min)
2026-10-20 18:57:05 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (3 of ~12 min)
2026-10-20 18:58:05 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (4 of ~12 min)
2026-10-20 18:59:05 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (5 of ~12 min)
2026-10-20 19:00:05 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (6 of ~12 min)
2026-10-20 19:01:05 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (7 of ~12 min)
2026-10-20 19:02:05 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (8 of ~12 min)
2026-10-20 19:03:05 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (9 of ~12 min)
2026-10-20 19:04:05 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (10 of ~12 min)
2026-10-20 19:05:05 produce: rendering · Clips 1/8 · Scene 1: animating on the studio GPU (11 of ~12 min)
2026-10-20 19:09:25 produce: rendering · Clips 2/8 · Scene 2: reading the approved frame to plan its motion
2026-10-20 19:09:46 produce: rendering · Clips 2/8 · Scene 2: queued on the studio GPU
2026-10-20 19:10:06 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (0 of ~12 min)
2026-10-20 19:11:06 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (1 of ~12 min)
2026-10-20 19:12:06 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (2 of ~12 min)
2026-10-20 19:13:06 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (3 of ~12 min)
2026-10-20 19:14:06 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (4 of ~12 min)
2026-10-20 19:15:06 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (5 of ~12 min)
2026-10-20 19:16:06 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (6 of ~12 min)
2026-10-20 19:17:06 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (7 of ~12 min)
2026-10-20 19:18:06 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (8 of ~12 min)
2026-10-20 19:19:06 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (9 of ~12 min)
2026-10-20 19:20:06 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (10 of ~12 min)
2026-10-20 19:21:06 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (11 of ~12 min)
2026-10-20 19:21:26 produce: rendering · Clips 2/8 · Scene 2: motion part 2/2 continues from the last frame
2026-10-20 19:21:46 produce: rendering · Clips 2/8 · Scene 2: queued on the studio GPU
2026-10-20 19:22:26 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (0 of ~12 min)
2026-10-20 19:23:26 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (1 of ~12 min)
2026-10-20 19:24:26 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (2 of ~12 min)
2026-10-20 19:25:26 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (3 of ~12 min)
2026-10-20 19:26:26 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (4 of ~12 min)
2026-10-20 19:27:26 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (5 of ~12 min)
2026-10-20 19:28:26 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (6 of ~12 min)
2026-10-20 19:29:26 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (7 of ~12 min)
2026-10-20 19:30:26 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (8 of ~12 min)
2026-10-20 19:31:27 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (9 of ~12 min)
2026-10-20 19:32:27 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (10 of ~12 min)
2026-10-20 19:33:27 produce: rendering · Clips 2/8 · Scene 2: animating on the studio GPU (11 of ~12 min)
2026-10-20 19:37:27 produce: rendering · Clips 3/8 · Scene 3: reading the approved frame to plan its motion
2026-10-20 19:37:47 produce: rendering · Clips 3/8 · Scene 3: queued on the studio GPU
2026-10-20 19:38:07 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (0 of ~12 min)
2026-10-20 19:39:07 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (1 of ~12 min)
2026-10-20 19:40:07 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (2 of ~12 min)
2026-10-20 19:41:07 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (3 of ~12 min)
2026-10-20 19:42:07 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (4 of ~12 min)
2026-10-20 19:43:07 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (5 of ~12 min)
2026-10-20 19:44:07 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (6 of ~12 min)
2026-10-20 19:45:07 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (7 of ~12 min)
2026-10-20 19:46:07 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (8 of ~12 min)
2026-10-20 19:47:07 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (9 of ~12 min)
2026-10-20 19:48:07 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (10 of ~12 min)
2026-10-20 19:49:07 produce: rendering · Clips 3/8 · Scene 3: motion part 2/2 continues from the last frame
2026-10-20 19:49:27 produce: rendering · Clips 3/8 · Scene 3: queued on the studio GPU
2026-10-20 19:49:47 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (0 of ~12 min)
2026-10-20 19:50:47 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (1 of ~12 min)
2026-10-20 19:51:47 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (2 of ~12 min)
2026-10-20 19:52:48 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (3 of ~12 min)
2026-10-20 19:53:48 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (4 of ~12 min)
2026-10-20 19:54:48 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (5 of ~12 min)
2026-10-20 19:55:48 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (6 of ~12 min)
2026-10-20 19:56:48 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (7 of ~12 min)
2026-10-20 19:57:48 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (8 of ~12 min)
2026-10-20 19:58:48 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (9 of ~12 min)
2026-10-20 19:59:48 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (10 of ~12 min)
2026-10-20 20:00:48 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (11 of ~12 min)
2026-10-20 20:07:48 produce: rendering · Clips 3/8 · Scene 3: queued on the studio GPU
2026-10-20 20:08:28 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (0 of ~12 min)
2026-10-20 20:09:28 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (1 of ~12 min)
2026-10-20 20:10:28 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (2 of ~12 min)
2026-10-20 20:11:28 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (3 of ~12 min)
2026-10-20 20:12:29 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (4 of ~12 min)
2026-10-20 20:13:29 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (5 of ~12 min)
2026-10-20 20:14:29 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (6 of ~12 min)
2026-10-20 20:15:29 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (7 of ~12 min)
2026-10-20 20:16:29 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (8 of ~12 min)
2026-10-20 20:17:29 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (9 of ~12 min)
2026-10-20 20:18:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (10 of ~12 min)
2026-10-20 20:19:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (11 of ~12 min)
2026-10-20 20:19:29 produce: rendering · Clips 3/8 · Scene 3: motion part 2/2 continues from the last frame
2026-10-20 20:19:49 produce: rendering · Clips 3/8 · Scene 3: queued on the studio GPU
2026-10-20 20:20:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (0 of ~12 min)
2026-10-20 20:21:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (1 of ~12 min)
2026-10-20 20:22:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (2 of ~12 min)
2026-10-20 20:23:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (3 of ~12 min)
2026-10-20 20:24:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (4 of ~12 min)
2026-10-20 20:25:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (5 of ~12 min)
2026-10-20 20:26:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (6 of ~12 min)
2026-10-20 20:27:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (7 of ~12 min)
2026-10-20 20:28:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (8 of ~12 min)
2026-10-20 20:29:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (9 of ~12 min)
2026-10-20 20:30:09 produce: rendering · Clips 3/8 · Scene 3: animating on the studio GPU (10 of ~12 min)
2026-10-20 20:38:50 produce: rendering · Clips 4/8 · Scene 4: reading the approved frame to plan its motion
2026-10-20 20:39:10 produce: rendering · Clips 4/8 · Scene 4: queued on the studio GPU
2026-10-20 20:39:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (0 of ~12 min)
2026-10-20 20:40:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (1 of ~12 min)
2026-10-20 20:41:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (2 of ~12 min)
2026-10-20 20:42:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (3 of ~12 min)
2026-10-20 20:43:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (4 of ~12 min)
2026-10-20 20:44:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (5 of ~12 min)
2026-10-20 20:45:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (6 of ~12 min)
2026-10-20 20:46:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (7 of ~12 min)
2026-10-20 20:47:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (8 of ~12 min)
2026-10-20 20:48:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (9 of ~12 min)
2026-10-20 20:49:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (10 of ~12 min)
2026-10-20 20:50:50 produce: rendering · Clips 4/8 · Scene 4: motion part 2/2 continues from the last frame
2026-10-20 20:51:30 produce: rendering · Clips 4/8 · Scene 4: queued on the studio GPU
2026-10-20 20:51:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (0 of ~12 min)
2026-10-20 20:52:50 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (1 of ~12 min)
2026-10-20 20:53:51 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (2 of ~12 min)
2026-10-20 20:54:51 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (3 of ~12 min)
2026-10-20 20:55:51 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (4 of ~12 min)
2026-10-20 20:56:51 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (5 of ~12 min)
2026-10-20 20:57:51 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (6 of ~12 min)
2026-10-20 20:58:51 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (7 of ~12 min)
2026-10-20 20:59:51 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (8 of ~12 min)
2026-10-20 21:00:51 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (9 of ~12 min)
2026-10-20 21:01:51 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (10 of ~12 min)
2026-10-20 21:02:51 produce: rendering · Clips 4/8 · Scene 4: animating on the studio GPU (11 of ~12 min)
2026-10-20 21:06:51 produce: rendering · Clips 5/8 · Scene 5: reading the approved frame to plan its motion
2026-10-20 21:07:11 produce: rendering · Clips 5/8 · Scene 5: queued on the studio GPU
2026-10-20 21:07:51 produce: rendering · Clips 5/8 · Scene 5: animating on the studio GPU (0 of ~12 min)
2026-10-20 21:08:51 produce: rendering · Clips 5/8 · Scene 5: animating on the studio GPU (1 of ~12 min)
2026-10-20 21:09:51 produce: rendering · Clips 5/8 · Scene 5: animating on the studio GPU (2 of ~12 min)
2026-10-20 21:10:51 produce: rendering · Clips 5/8 · Scene 5: animating on the studio GPU (3 of ~12 min)
2026-10-20 21:11:51 produce: rendering · Clips 5/8 · Scene 5: animating on the studio GPU (4 of ~12 min)
2026-10-20 21:12:51 produce: rendering · Clips 5/8 · Scene 5: animating on the studio GPU (5 of ~12 min)
2026-10-20 21:13:51 produce: rendering · Clips 5/8 · Scene 5: animating on the studio GPU (6 of ~12 min)
2026-10-20 21:14:51 produce: rendering · Clips 5/8 · Scene 5: animating on the studio GPU (7 of ~12 min)
2026-10-20 21:15:52 produce: rendering · Clips 5/8 · Scene 5: animating on the studio GPU (8 of ~12 min)
2026-10-20 21:16:52 produce: rendering · Clips 5/8 · Scene 5: animating on the studio GPU (9 of ~12 min)
2026-10-20 21:17:52 produce: rendering · Clips 5/8 · Scene 5: animating on the studio GPU (10 of ~12 min)
2026-10-20 21:20:32 produce: rendering · Clips 6/8 · Scene 6: reading the approved frame to plan its motion
2026-10-20 21:20:52 produce: rendering · Clips 6/8 · Scene 6: queued on the studio GPU
2026-10-20 21:21:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (0 of ~12 min)
2026-10-20 21:22:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (1 of ~12 min)
2026-10-20 21:23:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (2 of ~12 min)
2026-10-20 21:24:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (3 of ~12 min)
2026-10-20 21:25:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (4 of ~12 min)
2026-10-20 21:26:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (5 of ~12 min)
2026-10-20 21:27:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (6 of ~12 min)
2026-10-20 21:28:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (7 of ~12 min)
2026-10-20 21:29:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (8 of ~12 min)
2026-10-20 21:30:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (9 of ~12 min)
2026-10-20 21:31:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (10 of ~12 min)
2026-10-20 21:32:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (11 of ~12 min)
2026-10-20 21:32:32 produce: rendering · Clips 6/8 · Scene 6: motion part 2/2 continues from the last frame
2026-10-20 21:32:52 produce: rendering · Clips 6/8 · Scene 6: queued on the studio GPU
2026-10-20 21:33:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (0 of ~12 min)
2026-10-20 21:34:12 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (1 of ~12 min)
2026-10-20 21:35:13 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (2 of ~12 min)
2026-10-20 21:36:13 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (3 of ~12 min)
2026-10-20 21:37:13 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (4 of ~12 min)
2026-10-20 21:38:13 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (5 of ~12 min)
2026-10-20 21:39:13 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (6 of ~12 min)
2026-10-20 21:40:13 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (7 of ~12 min)
2026-10-20 21:41:13 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (8 of ~12 min)
2026-10-20 21:42:13 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (9 of ~12 min)
2026-10-20 21:43:13 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (10 of ~12 min)
2026-10-20 21:44:13 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (11 of ~12 min)
2026-10-20 21:48:13 produce: rendering · Clips 6/8 · Scene 6: queued on the studio GPU
2026-10-20 21:48:53 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (0 of ~12 min)
2026-10-20 21:49:53 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (1 of ~12 min)
2026-10-20 21:50:53 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (2 of ~12 min)
2026-10-20 21:51:53 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (3 of ~12 min)
2026-10-20 21:52:53 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (4 of ~12 min)
2026-10-20 21:53:53 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (5 of ~12 min)
2026-10-20 21:54:53 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (6 of ~12 min)
2026-10-20 21:55:53 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (7 of ~12 min)
2026-10-20 21:56:54 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (8 of ~12 min)
2026-10-20 21:57:54 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (9 of ~12 min)
2026-10-20 21:58:54 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (10 of ~12 min)
2026-10-20 21:59:54 produce: rendering · Clips 6/8 · Scene 6: motion part 2/2 continues from the last frame
2026-10-20 22:00:14 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (0 of ~12 min)
2026-10-20 22:01:14 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (1 of ~12 min)
2026-10-20 22:02:14 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (2 of ~12 min)
2026-10-20 22:03:14 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (3 of ~12 min)
2026-10-20 22:04:14 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (4 of ~12 min)
2026-10-20 22:05:14 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (5 of ~12 min)
2026-10-20 22:06:14 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (6 of ~12 min)
2026-10-20 22:07:14 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (7 of ~12 min)
2026-10-20 22:08:14 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (8 of ~12 min)
2026-10-20 22:09:14 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (9 of ~12 min)
2026-10-20 22:10:14 produce: rendering · Clips 6/8 · Scene 6: animating on the studio GPU (10 of ~12 min)
2026-10-20 22:14:34 produce: rendering · Clips 7/8 · Scene 7: reading the approved frame to plan its motion
2026-10-20 22:14:54 produce: rendering · Clips 7/8 · Scene 7: queued on the studio GPU
2026-10-20 22:15:34 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (0 of ~12 min)
2026-10-20 22:16:34 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (1 of ~12 min)
2026-10-20 22:17:34 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (2 of ~12 min)
2026-10-20 22:18:34 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (3 of ~12 min)
2026-10-20 22:19:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (4 of ~12 min)
2026-10-20 22:20:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (5 of ~12 min)
2026-10-20 22:21:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (6 of ~12 min)
2026-10-20 22:22:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (7 of ~12 min)
2026-10-20 22:23:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (8 of ~12 min)
2026-10-20 22:24:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (9 of ~12 min)
2026-10-20 22:25:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (10 of ~12 min)
2026-10-20 22:26:35 produce: rendering · Clips 7/8 · Scene 7: motion part 2/2 continues from the last frame
2026-10-20 22:26:55 produce: rendering · Clips 7/8 · Scene 7: queued on the studio GPU
2026-10-20 22:27:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (0 of ~12 min)
2026-10-20 22:28:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (1 of ~12 min)
2026-10-20 22:29:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (2 of ~12 min)
2026-10-20 22:30:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (3 of ~12 min)
2026-10-20 22:31:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (4 of ~12 min)
2026-10-20 22:32:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (5 of ~12 min)
2026-10-20 22:33:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (6 of ~12 min)
2026-10-20 22:34:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (7 of ~12 min)
2026-10-20 22:35:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (8 of ~12 min)
2026-10-20 22:36:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (9 of ~12 min)
2026-10-20 22:37:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (10 of ~12 min)
2026-10-20 22:38:35 produce: rendering · Clips 7/8 · Scene 7: animating on the studio GPU (11 of ~12 min)
2026-10-20 22:44:16 produce: rendering · Clips 8/8 · Scene 8: reading the approved frame to plan its motion
2026-10-20 22:44:36 produce: rendering · Clips 8/8 · Scene 8: queued on the studio GPU
2026-10-20 22:45:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (0 of ~12 min)
2026-10-20 22:46:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (1 of ~12 min)
2026-10-20 22:47:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (2 of ~12 min)
2026-10-20 22:48:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (3 of ~12 min)
2026-10-20 22:49:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (4 of ~12 min)
2026-10-20 22:50:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (5 of ~12 min)
2026-10-20 22:51:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (6 of ~12 min)
2026-10-20 22:52:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (7 of ~12 min)
2026-10-20 22:53:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (8 of ~12 min)
2026-10-20 22:54:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (9 of ~12 min)
2026-10-20 22:55:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (10 of ~12 min)
2026-10-20 22:56:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (11 of ~12 min)
2026-10-20 22:56:36 produce: rendering · Clips 8/8 · Scene 8: motion part 2/2 continues from the last frame
2026-10-20 22:56:56 produce: rendering · Clips 8/8 · Scene 8: queued on the studio GPU
2026-10-20 22:57:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (0 of ~12 min)
2026-10-20 22:58:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (1 of ~12 min)
2026-10-20 22:59:16 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (2 of ~12 min)
2026-10-20 23:00:17 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (3 of ~12 min)
2026-10-20 23:01:17 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (4 of ~12 min)
2026-10-20 23:02:17 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (5 of ~12 min)
2026-10-20 23:03:17 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (6 of ~12 min)
2026-10-20 23:04:17 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (7 of ~12 min)
2026-10-20 23:05:17 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (8 of ~12 min)
2026-10-20 23:06:17 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (9 of ~12 min)
2026-10-20 23:07:17 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (10 of ~12 min)
2026-10-20 23:08:17 produce: rendering · Clips 8/8 · Scene 8: animating on the studio GPU (11 of ~12 min)
2026-10-20 23:12:57 produce: rendering · Stitching
2026-10-20 23:13:37 produce: rendering · QA & metadata
2026-10-20 23:19:38 produce: needs_rework · Character QC failed on scene 6 after regeneration — fix before approving
2026-10-20 23:19:38 produce finished: done  (314.3 min)
```
