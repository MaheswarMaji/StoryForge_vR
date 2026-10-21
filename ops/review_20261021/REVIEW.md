# Critical review — new videos (2026-10-21)

Videos examined:
- **Acceptance** (`6ad7aa6bbd5f25c0e1caf6c9`) — Ganesha's parikrama, 2D-anime, 8 scenes, 51.7 s
  (`refs.jpg` reference portraits, `stills.jpg` scene stills, `clips_00.jpg` / `clips_04.jpg` start/middle/end of each clip)
- **Dhundhumar v2** (`6ad75f41efa47e07de095f3e`) — painterly cinematic, 8 scenes, 70.5 s (`../e2e_dhundhumar_v2_frames.jpg`)

## What works
Devanagari narration and captions; narration QC 78–95 % on every scene; distinct, mostly consistent faces/costumes from
the standard-character portraits (Shiva's blue skin + trident + tiger skin, Kartikeya's spear + peacock, Ganesha's mouse);
SFX placed; picture covers the whole narration (no freeze); lip-sync, motion transfer, edits and re-takes all ran.

## Issues found

| # | Issue | Where | Root cause | Fix |
|---|---|---|---|---|
| 1 | **Extra character** — a second woman (orange sari) beside Parvati | Acceptance scene 2, whole clip | QC's hard rule only limited *animal* heads, against the whole story bible — extra humans never failed | **Done:** per-scene figure-count rule (figures ≤ scene cast unless the text mentions a crowd/army…), head types vs the *scene's* cast |
| 2 | **Extra giant multi-armed figure** behind Uttanka | Dhundhumar v2 scenes 1–4 | same as 1 | **Done** (same rule) |
| 3 | **Ganesha's arms / ayudhas change** (4 ↔ 2 arms; modak, axe, lotus, noose move between hands) | Acceptance scenes 3, 5–7 | scene prompts never stated arms or which hand holds what; bible said "four arms holding a modak, axe, noose and lotus" with no hand mapping; QC did not look at arms | **Done:** every image prompt carries a *scene direction* (each character's signature: head, skin, exact arms, per-hand objects, costume + position); standard multi-armed deities now have explicit per-hand assignments (Ganesha, Vishnu, Lakshmi, Brahma, Saraswati, Durga, Kali; portraits re-rendering); QC arms rule (character identifiable by unique head type must show the bible's arm count) |
| 4 | **Thin, repetitive scene prompts** → line-up compositions, no acting ("running his parikrama" = standing) | both videos | the script writer wrote one-line or portrait-like prompts | **Done:** writer must stage each scene (positions, poses, interaction, the event itself, never a row facing camera); repetitive-visuals gate retries the script; prompts now also get the direction block |
| 5 | **Cast vs prompt mismatch** — scene about Kartikeya shows Ganesha, Parvati, Shiva | Acceptance scene 6 | nothing reconciled the names in the prompt with the scene's cast | **Done:** cast follows the characters named in the prompt |
| 6 | **Clip model adds people / moves objects** | Acceptance scene 7 (both takes rejected), Dhundhumar v2 scene 6 | generic "keep every character" clause in the motion prompt | **Done:** motion prompts carry per-character invariants ("exactly N figures for the whole shot; each keeps head, skin, arms and the same objects in the same hands: …") |
| 7 | **Relight changed Shiva's skin** (blue → brown) | Acceptance scene 1 after the test's relight + library-background edits | edit instruction did not protect character colours | **Done:** edit instructions carry the same invariants; QC re-runs after every edit |
| 8 | Demon never on screen, no fire/desert; lotus decoration everywhere | Dhundhumar v2 | portrait-style prompts (see 4) | **Done** via 4/5 (antagonist must be visible and in cast in fight/threat scenes) |
| 9 | Repeated lesson line | Dhundhumar v2 scenes 7–8 | 1 duplicate below the hard-fail threshold | **Done:** leftover duplicates are dropped |
| 10 | Fact-check fails but the render continues | both | editor corrections are reported, not enforced | open — recommend applying corrections before render |
| 11 | Shorter than target (51.7 s for 45-s target OK; 70.5 s for 90 s) | Dhundhumar v2 | 8 chunks instead of 9 | minor |

## QC re-check of the acceptance stills with the new rules (2026-10-21)
| Scene | Before | After |
|---|---|---|
| 2 (extra woman) | passed | **FAIL** — "4 figures, but this scene's cast is 3 (Ganesha, Parvati, Shiva) — an extra or duplicated character appeared" |
| 3 (Ganesha with 2 arms) | passed | **FAIL** — "Ganesha is drawn with 2 arms; the character bible says 4" |
| 5, 7 (four arms, right cast) | passed | pass |
A failing still now goes through the remediation ladder (contrasting re-render with separate references → fresh
composition, both with the new direction block) before any animation.

## Still to verify
A re-render of the acceptance story's stills and clips with the new direction + QC (`ops/review_20261021/` will get
`after_*` sheets).
