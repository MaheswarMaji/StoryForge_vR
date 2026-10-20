# Server core allocation — audit and recommendation (2026-10-20)

Machine: 2 × AMD EPYC 9334 (64 cores, 1 thread/core), NUMA node 0 = cores 0-31, node 1 = cores 32-63, 250 GB RAM,
1 × NVIDIA A2 (15 GB). Load average during the audit: 110-116.

## What is live

| App | Heavy parts | Priority today | Cores today |
|---|---|---|---|
| StoryForge | `ollama.service` (:11434, also used by the studio's director step), API, studio GPU queue | Ollama nice 10, affinity 0-47; API nice 0 | Ollama: **46 cores** in the audit sample (a vision check running on CPU) |
| RLKB | 6 Ollama servers (:11435-:11441), worker, QC, embeddings, search sync | idle class / nice 19 (good) | ~10 cores in the sample; 25 cores in the snapshot |
| qualifAI | bank/pdf workers | nice 19 + CPUQuota 2 cores each (good) | <0.5 |
| NyAI (+ staging) | API, Mongo | nice 0 | <0.5 |

Measured over 10 s: 56 of 64 cores busy, 46 of them StoryForge's Ollama.

## Findings

1. **Priorities are already sensible.** RLKB batch work runs in the idle scheduling class, so it only gets CPU time that
   nobody else wants. CPU *time* is not what slows StoryForge.
2. **Memory bandwidth is the shared bottleneck.** CPU LLM inference is limited by memory bandwidth, not cores. Idle-class
   jobs still saturate the memory controllers of the NUMA node they run on, so every model call on that node slows down
   (the studio's director step hit its 240 s limit repeatedly).
3. **StoryForge over-subscribed itself.** `OLLAMA_NUM_THREAD=56` per call and an uncapped CPU fallback for the vision
   check (one call took 46 cores for 10+ min). Fixed on the StoryForge side (below).
4. **RLKB's analysis Ollama is not actually pinned.** `ollama-rlkb-cpu0` is described as "pinned to NUMA node 0", but
   systemd shows no CPU affinity, so it can land on the same memory node as StoryForge.

## Applied on the StoryForge side (no effect on other apps)

- `OLLAMA_NUM_THREAD` 56 → 24 for StoryForge's text-model calls.
- Vision QC uses the GPU (releasing an idle ComfyUI first, like clip jobs do); its CPU fallback is capped at 12 threads.
- Studio regenerations no longer call the CPU director LLM (deterministic fresh composition).

## Recommended split (needs your OK — touches RLKB and the shared Ollama unit)

| Cores | NUMA | Who | Why |
|---|---|---|---|
| 0-23 | 0 | `ollama.service` (StoryForge + studio director) | interactive / user-facing renders get a memory node mostly to themselves |
| 24-31 | 0 | web APIs, databases, studio CPU queue (unpinned is fine; they are light) | headroom for request latency |
| 32-63 | 1 | all RLKB batch Ollama servers + workers, qualifAI workers | batch throughput on its own memory node |

Concretely:
1. `ollama.service`: `CPUAffinity=0-23` (was 0-47). With 24 threads per call this matches the thread cap.
2. RLKB batch Ollama servers (`ollama-rlkb-cpu0`, `-cpu1`, `-qc`, `-qc2`, `-embed`): `CPUAffinity=32-63` and
   `NUMAPolicy=bind` / `NUMAMask=1`, so their memory traffic stays on node 1. Keep idle class / nice 19.
   `ollama-rlkb-query` (user searches, nice 5) can stay unpinned.
3. Optionally cap each RLKB batch Ollama at `CPUQuota=1600%` (16 cores) so two large QC models cannot use the whole node.
4. Re-measure after a day: StoryForge LLM call latency and RLKB throughput (RLKB's loadlog already records load).

Expected effect: StoryForge and studio model calls stop being slowed by RLKB's memory traffic; RLKB keeps a full NUMA
node (32 cores) for batch work, which it rarely exceeds today.
