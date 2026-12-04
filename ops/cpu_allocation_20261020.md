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
4. **Correction:** RLKB IS pinned — through `numactl` in each unit's ExecStart (systemd's own CPUAffinity field is
   empty, which first misled this audit): analysis cpu0 0-31 + node-0 memory, query 30-31, QC2 32-47, embed 48-55,
   QC 56-63, all node-1 memory. The shared Ollama (`ollama.service`, NyAI + StoryForge + studio director) ran on
   0-47, i.e. also on RLKB QC2's cores 32-47 on the other memory node.

## Applied on the StoryForge side (no effect on other apps)

- `OLLAMA_NUM_THREAD` 56 → 24 for StoryForge's text-model calls.
- Vision QC uses the GPU (releasing an idle ComfyUI first, like clip jobs do); its CPU fallback is capped at 12 threads.
- Studio regenerations no longer call the CPU director LLM (deterministic fresh composition).

## Applied 2026-10-20 (owner approved)

RLKB's layout is already deliberate and was left untouched. Only the shared Ollama moved:

| Cores | NUMA | Who |
|---|---|---|
| 0-29 | 0 | `ollama.service` — NyAI (qwen2.5:14b, 32 threads), StoryForge (24 threads), studio director; nice 10 |
| 0-31 | 0 | RLKB analysis (`ollama-rlkb-cpu0`, idle class: yields CPU to the above) |
| 30-31 | 0 | RLKB query embeddings |
| 32-47 | 1 | RLKB QC2 (32B) — `cpu1` idle |
| 48-55 | 1 | RLKB embeddings |
| 56-63 | 1 | RLKB QC (32B) |

- `~/.config/systemd/user/ollama.service.d/priority.conf`: `CPUAffinity=0-29` (was 0-47); applied live with
  `taskset -a` (no restart, no interrupted requests); new model runners inherit it.
- StoryForge caps: 24 LLM threads, vision QC on the GPU (CPU fallback 12 threads).
- Rollback: copy `ops/systemd/ollama.priority.conf.before_20261020` back, `systemctl --user daemon-reload`, and
  `taskset -a -cp 0-47 <ollama pids>` (or restart ollama.service when idle).
- Verified with each app's own health check (see below).

## Update 2026-11-07 (owner: "free cores from rlkb so that all apps run properly")

Live 11:22 IST, persistent through systemd drop-ins (no RLKB restart; applied to running processes with `taskset -a`):

| Service | Before | After |
|---|---|---|
| `ollama.service` (:11434, StoryForge + NyAI + studio director) | 0-29 (+48-55 live) | **0-23**, nice 10 — drop-in `ollama.service.d/priority.conf` |
| `ollama-rlkb-cpu0` (:11435, RLKB analysis qwen2.5:14b, idle class) | numactl node 0 = 0-31 | **24-31**, node-0 memory — drop-in `ollama-rlkb-cpu0.service.d/cores.conf` |
| RLKB query 30-31, QC2 32-47, embed 48-55, QC 56-63 | unchanged | unchanged |

Why: two memory-bound LLMs on node 0 slowed each other whatever the priorities; the server sat at load 80-120 and
StoryForge's local voice (Kokoro, 64 threads) took 70 s per sentence — four renders failed. Kokoro is now also capped at
8 threads (router.KOKORO_THREADS). Revert: delete `cores.conf`, restore `ops/systemd/ollama.priority.conf.before_20261107`,
`systemctl --user daemon-reload`, restart the two services when idle.
