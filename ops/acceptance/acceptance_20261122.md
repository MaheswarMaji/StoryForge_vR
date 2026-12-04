# Acceptance test — OpenArt roadmap + review fixes (live API, end to end)

- Story `6b01f84090a121e00bf4edb1` · 5 PASS · 4 FAIL · 1 SKIP · finished 2026-11-22 02:16

| Item | Check | Result | Evidence |
|---|---|---|---|
| 6 Templates | template catalog served | **PASS** | 9 templates |
| 6 Templates | story records its template | **PASS** | puranic_legend |
| Fix: Devanagari | narration in Devanagari | **PASS** | no script |
| Fix: scene visuals | scene prompts are distinct events (no repeated portraits) | **PASS** | [] |
| Fix: duplicates | no repeated narration lines | **PASS** | None |
| Fix: lessons | one to two lesson scenes | **FAIL** | 0 lesson scenes |
| 1 Character library | story characters matched to standard characters | **FAIL** | [] |
| 7 Camera control | script writer sets shot angles | **FAIL** | [] |
| 2 Smart Shot | key scenes split into shots at script time | **SKIP** | no key scene had two 5+-word sentences |
| Harness | test run | **FAIL** | KeyError: 'chunks' |

## Log
```
01:30:00 [PASS] 6 Templates · template catalog served · 9 templates
01:30:00 story 6b01f84090a121e00bf4edb1
02:16:40 script: done in 47 min 
02:16:40 [PASS] 6 Templates · story records its template · puranic_legend
02:16:40 [PASS] Fix: Devanagari · narration in Devanagari · no script
02:16:40 [PASS] Fix: scene visuals · scene prompts are distinct events (no repeated portraits) · []
02:16:40 [PASS] Fix: duplicates · no repeated narration lines · None
02:16:40 [FAIL] Fix: lessons · one to two lesson scenes · 0 lesson scenes
02:16:40 [FAIL] 1 Character library · story characters matched to standard characters · []
02:16:40 [FAIL] 7 Camera control · script writer sets shot angles · []
02:16:40 [SKIP] 2 Smart Shot · key scenes split into shots at script time · no key scene had two 5+-word sentences
02:16:40 [FAIL] Harness · test run · KeyError: 'chunks'
```
