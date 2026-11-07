"""Dynamic CPU-core lending for the shared Ollama (owner 2026-10-22: "dynamic allocation of cores — when NyAI and
RLKB are idle, let their cores be shared with other applications").

Every minute (timer storyforge-cores): measure each RLKB core group's LIVE CPU use (its ollama process tree, from
/proc), and lend the group's cores to the main Ollama (StoryForge + NyAI, base cores 0-29) only after 3 consecutive idle
minutes (< 15 % of the group); reclaim them the moment the group uses > 30 %. RLKB's interactive query cores (30-31)
are never lent; RLKB keeps its own pinning — we only widen/shrink the main Ollama's affinity (taskset). The main
Ollama runs at nice 10 and RLKB at 19, so reclaiming fast matters: it happens within one minute.
State: ~/logs/core_governor.json (read by services/llm for its thread count).
"""
import json, os, subprocess, time
from pathlib import Path

STATE = Path.home() / "logs" / "core_governor.json"
BASE = list(range(0, 30))
GROUPS = {"qc2": ("ollama-rlkb-qc2.service", list(range(32, 48))),
          "embed": ("ollama-rlkb-embed.service", list(range(48, 56))),
          "qc": ("ollama-rlkb-qc.service", list(range(56, 64)))}
IDLE, BUSY, IDLE_RUNS = 0.15, 0.30, 3
TICK = os.sysconf("SC_CLK_TCK")


def _main_pid(unit: str) -> int:
    out = subprocess.run(["systemctl", "--user", "show", unit, "-p", "MainPID", "--value"], capture_output=True, text=True).stdout.strip()
    return int(out) if out.isdigit() else 0


def _tree(pid: int) -> list:
    pids, todo = [], [pid]
    while todo:
        p = todo.pop()
        if p <= 0:
            continue
        pids.append(p)
        try:
            for t in Path(f"/proc/{p}/task").iterdir():
                kids = Path(f"/proc/{p}/task/{t.name}/children")
                if kids.exists():
                    todo += [int(x) for x in kids.read_text().split()]
        except OSError:
            pass
    return list(dict.fromkeys(pids))


def _cpu_ticks(pids: list) -> int:
    total = 0
    for p in pids:
        try:
            f = Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()
            total += int(f[11]) + int(f[12])
        except (OSError, IndexError, ValueError):
            pass
    return total


def main():
    st = json.loads(STATE.read_text()) if STATE.exists() else {}
    trees = {g: _tree(_main_pid(u)) for g, (u, _) in GROUPS.items()}
    a = {g: _cpu_ticks(p) for g, p in trees.items()}
    time.sleep(5)
    b = {g: _cpu_ticks(p) for g, p in trees.items()}
    lent, runs, use = [], st.get("idle_runs", {}), {}
    for g, (_, cores) in GROUPS.items():
        frac = (b[g] - a[g]) / TICK / 5.0 / len(cores)   # share of the group's cores in use
        use[g] = round(frac, 3)
        if frac > BUSY:
            runs[g] = 0                                   # reclaim now
        elif frac < IDLE:
            runs[g] = runs.get(g, 0) + 1
        if runs.get(g, 0) >= IDLE_RUNS:
            lent.append(g)
    cores = sorted(set(BASE) | {c for g in lent for c in GROUPS[g][1]})
    main = _main_pid("ollama.service")
    # compare with the processes' ACTUAL affinity, not the last saved state (2026-11-07): after a manual taskset the
    # model runner sat on 30 cores while this file still said 38 → StoryForge ran 32 threads on 30 cores, llama.cpp's
    # threads spin-waited for each other and a call took 70 min at 0.1 tok/s with every render — and the GPU — waiting
    tree = _tree(main) if main else []

    def _actual(p):
        try:
            return sorted(os.sched_getaffinity(p))
        except OSError:
            return cores
    if tree and (cores != st.get("cores") or any(_actual(p) != cores for p in tree)):
        spec = ",".join(map(str, cores))
        for p in tree:
            subprocess.run(["taskset", "-a", "-cp", spec, str(p)], capture_output=True)
        print(f"{time.strftime('%F %T')} main Ollama cores -> {len(cores)} (lent: {lent or 'none'}); RLKB use {use}", flush=True)
    STATE.write_text(json.dumps({"cores": cores, "lent": lent, "idle_runs": runs, "use": use, "at": time.strftime("%F %T"),
                                 "threads": max(12, len(cores) - 6)}))


if __name__ == "__main__":
    main()
