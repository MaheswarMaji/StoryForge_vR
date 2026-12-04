"""A stills job record outlives its worker: a recycled PID must never read as a live worker (2026-11-22: October records
pointed at threads of the idle ComfyUI, so it was never released and renders died with POLL_TIMEOUT for days)."""
import json
import os
import subprocess
import sys
import threading

import pytest

from services import studio_local


@pytest.fixture
def record(tmp_path, monkeypatch):
    monkeypatch.setattr(studio_local, "paths", lambda: (tmp_path, None, None))
    d = tmp_path / "projects" / "storyforge_s1" / "stills_v011" / "run_a" / "jobs"
    d.mkdir(parents=True)
    return lambda **st: (d / "j.json").write_text(json.dumps(st))


@pytest.fixture
def worker():
    p = subprocess.Popen([sys.executable, "-c", "print(1, flush=True); import time; time.sleep(30)",
                          "/x/tools/studio_storyforge_stills_v002/batch.py"], stdout=subprocess.PIPE)
    p.stdout.readline()
    yield p.pid
    p.kill()
    p.wait()


def test_thread_id_is_not_a_worker(record):
    stop, up, tid = threading.Event(), threading.Event(), []
    t = threading.Thread(target=lambda: (tid.append(threading.get_native_id()), up.set(), stop.wait()))
    t.start()
    up.wait()
    try:
        record(status="RUNNING", worker_pid=tid[0])
        assert not studio_local.any_stills_alive()
        assert not studio_local.stills_alive("s1")
    finally:
        stop.set()
        t.join()


def test_unrelated_process_is_not_a_worker(record):
    record(status="RUNNING", worker_pid=os.getpid())
    assert not studio_local.any_stills_alive()


def test_finished_record_is_not_alive(record, worker):
    record(status="COMPLETE", worker_pid=worker)
    assert not studio_local.any_stills_alive()


def test_running_worker_is_alive(record, worker):
    record(status="RUNNING", worker_pid=worker)
    assert studio_local.any_stills_alive()
    assert studio_local.stills_alive("s1")
