"""The worker as a child process of the UI server (ADR 0009 §5).

The child lives in a kill-on-close Job Object: if the server dies, so does the worker, and the
M6 recovery redoes only the task that was running. A graceful stop is a file the worker reads
between tasks; after ``stop_timeout_s`` the tree is killed.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import psutil

from babelith.api.errors import ApiError
from babelith.infrastructure.lock import read_lock_holder
from babelith.infrastructure.proc import ProcessTree
from babelith.infrastructure.workspace import Workspace

WorkerStatus = Literal["stopped", "starting", "running", "stopping", "external"]


@dataclass(frozen=True)
class WorkerInfo:
    status: WorkerStatus
    pid: int | None
    suspended_reason: str | None
    last_exit_code: int | None


def worker_command(ws_root: Path) -> list[str]:
    return [sys.executable, "-m", "babelith", "--workspace", str(ws_root), "worker", "run"]


def _holder_pid(ws: Workspace) -> int | None:
    """PID of the live process holding the worker lock (a stale holder record is ignored)."""
    holder = read_lock_holder(ws.lock_path)
    if not holder or not isinstance(holder.get("pid"), int):
        return None
    pid: int = holder["pid"]
    try:
        proc = psutil.Process(pid)
        if proc.status() == psutil.STATUS_ZOMBIE:
            return None
        started = holder.get("started_at")
        # a recycled PID: the process started after the lock record was written
        if isinstance(started, str) and (
            proc.create_time() > datetime.fromisoformat(started).timestamp() + 1
        ):
            return None
    except (psutil.NoSuchProcess, ValueError):
        return None
    return pid


def _in_tree(pid: int | None, root_pid: int) -> bool:
    """On Windows the venv ``python.exe`` is a launcher: the worker is its child process."""
    if pid is None:
        return False
    if pid == root_pid:
        return True
    try:
        return pid in {c.pid for c in psutil.Process(root_pid).children(recursive=True)}
    except psutil.NoSuchProcess:
        return False


def _suspended_reason(ws: Workspace) -> str | None:
    try:
        data: Any = json.loads(ws.worker_state_path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    reason: object = data.get("suspended_reason")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    return reason if isinstance(reason, str) else None


def observe(ws: Workspace) -> WorkerInfo:
    """Worker state without a supervisor: a live lock holder is an external worker."""
    pid = _holder_pid(ws)
    if pid is None:
        return WorkerInfo("stopped", None, None, None)
    return WorkerInfo("external", pid, _suspended_reason(ws), None)


class WorkerSupervisor:
    def __init__(
        self,
        ws: Workspace,
        cmd: Sequence[str],
        env: Mapping[str, str],
        *,
        stop_timeout_s: float,
    ) -> None:
        self.ws = ws
        self.cmd = list(cmd)
        self.env = dict(env)
        self.stop_timeout_s = stop_timeout_s
        self._tree: ProcessTree | None = None
        self._stopping = False
        self._last_exit: int | None = None
        self._lock = threading.RLock()

    def _reap(self) -> None:
        tree = self._tree
        if tree is None:
            return
        code = tree.popen.poll()
        if code is not None:
            self._last_exit = code
            self._tree = None
            tree.kill_all(timeout_s=1)  # closes the job handle; the tree is already gone

    def info(self) -> WorkerInfo:
        with self._lock:
            self._reap()
            tree = self._tree
            if tree is None:
                seen = observe(self.ws)
                return WorkerInfo(seen.status, seen.pid, seen.suspended_reason, self._last_exit)
            holder = _holder_pid(self.ws)
            pid = holder if _in_tree(holder, tree.pid) else None
            if self._stopping:
                status: WorkerStatus = "stopping"
            else:
                status = "running" if pid is not None else "starting"
            # the PID shown is the process that runs the worker (it holds the lock)
            return WorkerInfo(status, pid or tree.pid, _suspended_reason(self.ws),
                              self._last_exit)  # fmt: skip

    def start(self) -> WorkerInfo:
        with self._lock:
            current = self.info()
            if current.status == "external":
                raise ApiError(409, "WORKER_EXTERNAL",
                               f"já existe um worker fora da UI (pid {current.pid})")  # fmt: skip
            if self._tree is not None:
                return current
            self.ws.stop_path.unlink(missing_ok=True)
            self._tree = ProcessTree.spawn(self.cmd, self.env, self.ws.root,
                                           self.ws.logs_dir / "worker-ui.log",
                                           pipes=False)  # fmt: skip
            return self.info()

    def stop(self) -> WorkerInfo:
        with self._lock:
            current = self.info()
            if current.status == "external":
                raise ApiError(409, "WORKER_EXTERNAL",
                               "o worker foi iniciado fora da UI; pare-o no terminal")  # fmt: skip
            tree = self._tree
            if tree is None:
                return current
            self._stopping = True
            self.ws.stop_path.touch()
        try:
            tree.popen.wait(timeout=self.stop_timeout_s)
        except subprocess.TimeoutExpired:
            tree.kill_all()
        finally:
            with self._lock:
                self._stopping = False
                self.ws.stop_path.unlink(missing_ok=True)
        return self.info()

    def close(self) -> None:
        """Server shutdown: stop the child (gracefully, then by force)."""
        if self._tree is not None:
            self.stop()
