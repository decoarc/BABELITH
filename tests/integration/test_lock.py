import subprocess
import sys
from pathlib import Path

import psutil
import pytest

from babelith.infrastructure.lock import WorkerAlreadyRunning, WorkerLock

HOLD_LOCK = Path(__file__).resolve().parents[1] / "fixtures" / "runtimes" / "hold_lock.py"


def test_second_worker_refused_and_lock_released_on_death(tmp_path: Path) -> None:
    lock = tmp_path / "ws 明" / "worker.lock"
    lock.parent.mkdir()
    holder = subprocess.Popen([sys.executable, str(HOLD_LOCK), str(lock)], stdout=subprocess.PIPE)
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == b"locked"
        with pytest.raises(WorkerAlreadyRunning) as e, WorkerLock(lock, "wks_b"):
            pass
        # no Windows o python.exe do venv é um launcher: o dono real pode ser o processo filho
        family = {holder.pid} | {c.pid for c in psutil.Process(holder.pid).children(recursive=True)}
        assert e.value.holder is not None and e.value.holder["pid"] in family
        assert e.value.holder["worker_session_id"] == "wks_holder"
    finally:
        # the venv launcher's child is the real lock owner: kill both and wait for both
        procs = [psutil.Process(holder.pid), *psutil.Process(holder.pid).children(recursive=True)]
        for proc in procs:
            proc.kill()
        psutil.wait_procs(procs, timeout=10)
        holder.wait()
    with WorkerLock(lock, "wks_c"):  # o SO liberou o lock com a morte do processo
        pass


def test_lock_is_reentrant_after_release(tmp_path: Path) -> None:
    lock = tmp_path / "worker.lock"
    with WorkerLock(lock, "a"):
        pass
    with WorkerLock(lock, "b"):
        pass
