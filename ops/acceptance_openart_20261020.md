# Acceptance test — OpenArt roadmap + review fixes (live API, end to end)

- Story `6ad7aa6bbd5f25c0e1caf6c9` · 30 PASS · 1 FAIL · 0 SKIP · finished 2026-10-21 04:29

| Item | Check | Result | Evidence |
|---|---|---|---|
| 6 Templates | template catalog served | **PASS** | 8 templates |
| 6 Templates | story records its template | **PASS** | puranic_legend |
| Fix: Devanagari | narration in Devanagari | **PASS** | क्या आप जानते हैं कि गणेश की सबसे बड़ी विशेषता क्या है? |
| Fix: scene visuals | scene prompts are distinct events (no repeated portraits) | **PASS** | ['Shiva and Parvati sitting on Mount Kailash, Ganesha standing beside th', 'Ganesha playing with his parents Shiva and Parvati on Mount Kailash, l', 'Kartikeya challenging Ganesha to a race, Ganesha looking determined, 9'] |
| Fix: duplicates | no repeated narration lines | **PASS** | None |
| Fix: lesson padding | at most one lesson scene | **PASS** | 1 lesson scenes |
| 1 Character library | story characters matched to standard characters | **PASS** | [('Ganesha', 'std_ganesha'), ('Parvati', 'std_parvati'), ('Shiva', 'std_shiva'), ('Kartikeya', 'std_kartikeya')] |
| 7 Camera control | script writer sets shot angles | **PASS** | ['wide', 'medium', 'wide', 'close', 'low_angle', 'full', 'wide'] |
| 2 Smart Shot | key scenes split into shots at script time | **PASS** | 2 shot chunks |
| 3 Director | scene shot/camera/SFX edit saved | **PASS** | {"changed":["camera","sfx","shot"]} |
| 3 Director | invalid camera rejected | **PASS** | 400 |
| 2 Smart Shot | director split of one scene | **PASS** | {"shots":[1,2],"scenes":8} |
| 9 Lip-sync | scene marked talking | **PASS** | scene 1: {"changed":["lipsync"]} |
| 10 Motion transfer | motion reference uploaded | **PASS** | scene 8: {"motion_ref":"07-c98e010f09.mp4","seconds":3.1} |
| Render | produce finished with a final video | **PASS** | done · needs_rework · Character QC failed on scene 7 after regeneration — fix before approving |
| Fix: frozen picture | final video stream as long as audio | **PASS** | {'video': 51.72, 'audio': 51.703991} |
| Fix: frozen picture | every scene clip's video covers its narration | **PASS** | 8 clips, short: [] |
| Fix: motion/narration sync | scenes animated in narration-synced parts | **PASS** | {'0': 2} |
| 9 Lip-sync | lip-sync applied in the render | **PASS** | done |
| 10 Motion transfer | scene animated from the driver video | **PASS** | {'motion_transfer': True, 'status': 'animated', 'reason': ''} |
| 5 SFX | sound effects placed under scenes | **PASS** | [{'scene': 0, 'sfx': ['library:wind/howling-wind-16918997.wav']}, {'scene': 3, 'sfx': ['library:wind/gentle-breeze-and-birds-singing-24003500.wav']}, {'scene': 4, 'sfx': ['library:wind/howling-wind-16918997.wav']}, {'scene': 5, 'sfx': ['library:applause/clapping-hurray-cropped-mons30153090.wav']}] |
| Fix: voice | narration QC ran on every scene and passed | **PASS** | {'0': 0.891, '1': 0.836, '2': 0.906, '3': 0.842, '4': 0.903, '5': 0.903, '6': 0.946, '7': 0.945} |
| Character QC | frame QC ran (no skipped checks) | **FAIL** | {'0': True, '1': True, '2': True, '3': True, '6': False, '7': True, '5': True, '4': True} |
| Asset library (two-way) | needs planned: library matches / new subjects | **PASS** | {'locations': [('Mount Kailash', 'mythic/kailash')], 'supplied': []} |
| Asset library (two-way) | approved scenes/characters harvested | **PASS** | 11 assets |
| 8 Image edits | relight applied to scene 1 (old still kept) | **PASS** | done · edits 1 |
| 8 Image edits | background replaced from the asset library | **PASS** | painterly_cinematic/village/indian_village_day_1: done |
| 3 Director | motion re-take with direction rendered | **PASS** | done · retake 3 |
| 1 Character library | own character + portrait rendered | **PASS** | done |
| 1 Character library | standard characters listed | **PASS** | 46 standard |
| Asset library (two-way) | asset API live | **PASS** | {"planned":1592,"done":54,"by_style":{"painterly_cinematic":{"character":20,"background":1,"element":2},"anime_2d":{"character":20,"scene":7,"element":4}},"paus |

## Log
```
23:22:43 [PASS] 6 Templates · template catalog served · 8 templates
23:22:43 story 6ad7aa6bbd5f25c0e1caf6c9
23:27:44 script: done in 5 min 
23:27:44 [PASS] 6 Templates · story records its template · puranic_legend
23:27:44 [PASS] Fix: Devanagari · narration in Devanagari · क्या आप जानते हैं कि गणेश की सबसे बड़ी विशेषता क्या है?
23:27:44 [PASS] Fix: scene visuals · scene prompts are distinct events (no repeated portraits) · ['Shiva and Parvati sitting on Mount Kailash, Ganesha standing beside th', 'Ganesha playing with his parents Shiva and Parvati on Mount Kailash, l', 'Kartikeya challenging Ganesha to a race, Ganesha l
23:27:44 [PASS] Fix: duplicates · no repeated narration lines · None
23:27:44 [PASS] Fix: lesson padding · at most one lesson scene · 1 lesson scenes
23:27:44 [PASS] 1 Character library · story characters matched to standard characters · [('Ganesha', 'std_ganesha'), ('Parvati', 'std_parvati'), ('Shiva', 'std_shiva'), ('Kartikeya', 'std_kartikeya')]
23:27:44 [PASS] 7 Camera control · script writer sets shot angles · ['wide', 'medium', 'wide', 'close', 'low_angle', 'full', 'wide']
23:27:44 [PASS] 2 Smart Shot · key scenes split into shots at script time · 2 shot chunks
23:27:44 [PASS] 3 Director · scene shot/camera/SFX edit saved · {"changed":["camera","sfx","shot"]}
23:27:44 [PASS] 3 Director · invalid camera rejected · 400
23:27:44 [PASS] 2 Smart Shot · director split of one scene · {"shots":[1,2],"scenes":8}
23:27:44 [PASS] 9 Lip-sync · scene marked talking · scene 1: {"changed":["lipsync"]}
23:27:44 [PASS] 10 Motion transfer · motion reference uploaded · scene 8: {"motion_ref":"07-c98e010f09.mp4","seconds":3.1}
02:47:24 produce: done in 200 min 
02:47:24 [PASS] Render · produce finished with a final video · done · needs_rework · Character QC failed on scene 7 after regeneration — fix before approving
02:47:24 [PASS] Fix: frozen picture · final video stream as long as audio · {'video': 51.72, 'audio': 51.703991}
02:47:24 [PASS] Fix: frozen picture · every scene clip's video covers its narration · 8 clips, short: []
02:47:24 [PASS] Fix: motion/narration sync · scenes animated in narration-synced parts · {'0': 2}
02:47:24 [PASS] 9 Lip-sync · lip-sync applied in the render · done
02:47:24 [PASS] 10 Motion transfer · scene animated from the driver video · {'motion_transfer': True, 'status': 'animated', 'reason': ''}
02:47:24 [PASS] 5 SFX · sound effects placed under scenes · [{'scene': 0, 'sfx': ['library:wind/howling-wind-16918997.wav']}, {'scene': 3, 'sfx': ['library:wind/gentle-breeze-and-birds-singing-24003500.wav']}, {'scene': 4, 'sfx': ['library:wind/howling-wind-16
02:47:24 [PASS] Fix: voice · narration QC ran on every scene and passed · {'0': 0.891, '1': 0.836, '2': 0.906, '3': 0.842, '4': 0.903, '5': 0.903, '6': 0.946, '7': 0.945}
02:47:24 [FAIL] Character QC · frame QC ran (no skipped checks) · {'0': True, '1': True, '2': True, '3': True, '6': False, '7': True, '5': True, '4': True}
02:47:24 [PASS] Asset library (two-way) · needs planned: library matches / new subjects · {'locations': [('Mount Kailash', 'mythic/kailash')], 'supplied': []}
02:47:24 [PASS] Asset library (two-way) · approved scenes/characters harvested · 11 assets
03:21:56 image edit (relight): done in 35 min 
03:21:56 [PASS] 8 Image edits · relight applied to scene 1 (old still kept) · done · edits 1
03:55:58 library background: done in 34 min 
03:55:58 [PASS] 8 Image edits · background replaced from the asset library · painterly_cinematic/village/indian_village_day_1: done
04:27:29 motion re-take: done in 32 min 
04:27:29 [PASS] 3 Director · motion re-take with direction rendered · done · retake 3
04:29:30 character portrait: done in 2 min 
04:29:30 [PASS] 1 Character library · own character + portrait rendered · done
04:29:30 [PASS] 1 Character library · standard characters listed · 46 standard
04:29:30 [PASS] Asset library (two-way) · asset API live · {"planned":1592,"done":54,"by_style":{"painterly_cinematic":{"character":20,"background":1,"element":2},"anime_2d":{"character":20,"scene":7,"element":4}},"paus
```
