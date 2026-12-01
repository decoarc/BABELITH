import json
import os
import subprocess
import sys
from pathlib import Path

import psutil
import pytest
from fixtures.fake_rt import FAKE, msg, wait_dead

from babelith.infrastructure.proc import ProcessTree, kill_registered

SPAWN_PARENT = Path(__file__).resolve().parents[1] / "fixtures" / "runtimes" / "spawn_parent.py"


def _handshake_with_grandchild(t: ProcessTree) -> int:
    assert t.popen.stdin is not None and t.popen.stdout is not None
    load = msg("load", "l", heartbeat_s=30, behavior={"spawn_grandchild": True})
    t.popen.stdin.write((json.dumps(load) + "\n").encode())
    t.popen.stdin.flush()
    while True:
        m = json.loads(t.popen.stdout.readline())
        if m["type"] == "ready":
            return int(m["payload"]["grandchild_pid"])


def test_kill_all_reaps_signal_ignoring_grandchild(tmp_path: Path) -> None:
    t = ProcessTree.spawn(
        [sys.executable, str(FAKE)], dict(os.environ), tmp_path, tmp_path / "e.log"
    )
    gpid = _handshake_with_grandchild(t)
    assert psutil.pid_exists(gpid) and t.alive()
    assert t.create_time > 0
    t.kill_all()
    assert wait_dead(gpid) and not t.alive()
    t.kill_all()  # idempotente


@pytest.mark.windows
@pytest.mark.skipif(sys.platform != "win32", reason="Job Object só existe no Windows")
def test_parent_death_kills_tree_via_job_object(tmp_path: Path) -> None:
    parent = subprocess.Popen(
        [sys.executable, str(SPAWN_PARENT), str(tmp_path)], stdout=subprocess.PIPE
    )
    assert parent.stdout is not None
    pids = json.loads(parent.stdout.readline())
    assert psutil.pid_exists(pids["engine_pid"]) and psutil.pid_exists(pids["grandchild_pid"])
    psutil.Process(parent.pid).kill()  # TerminateProcess: sem limpeza nenhuma no pai
    parent.wait(10)
    assert wait_dead(pids["engine_pid"]) and wait_dead(pids["grandchild_pid"])


def test_kill_registered_ignores_reused_pid() -> None:
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        ct = psutil.Process(p.pid).create_time()
        assert kill_registered([{"pid": p.pid, "create_time": ct + 1000}]) == 0
        assert p.poll() is None
        assert kill_registered([{"pid": p.pid, "create_time": ct}]) == 1
        assert wait_dead(p.pid)
        assert kill_registered([{"pid": p.pid, "create_time": ct}]) == 0  # já morto
    finally:
        p.kill()
