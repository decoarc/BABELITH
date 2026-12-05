"""Single worker per workspace via an OS file lock (spec §8.2 step 1, ADR 018).

Byte 0 is the locked region; holder info (JSON) lives from byte 1 so another process can read
it without touching the locked byte. The OS releases the lock when the process dies.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from babelith.domain.ids import utcnow_iso


class WorkerAlreadyRunning(Exception):
    def __init__(self, holder: dict[str, Any] | None) -> None:
        self.holder = holder
        pid = holder.get("pid") if holder else "?"
        super().__init__(f"worker já está em execução neste workspace (pid {pid})")


def _read_holder(fd: int) -> dict[str, Any] | None:
    try:
        os.lseek(fd, 1, os.SEEK_SET)
        raw = os.read(fd, 4096)
        data = json.loads(raw.decode("utf-8").strip("\x00 \n"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None  # pyright: ignore[reportUnknownVariableType]


def read_lock_holder(path: Path) -> dict[str, Any] | None:
    """Holder info of the worker lock, readable while another process holds byte 0."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return None
    try:
        return _read_holder(fd)
    finally:
        os.close(fd)


class WorkerLock:
    def __init__(self, path: Path, worker_session_id: str) -> None:
        self.path = path
        self.worker_session_id = worker_session_id
        self._fd: int | None = None

    def _try_lock(self, fd: int) -> bool:
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def __enter__(self) -> Self:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        if not self._try_lock(fd):
            holder = _read_holder(fd)
            os.close(fd)
            raise WorkerAlreadyRunning(holder)
        info = {"pid": os.getpid(), "worker_session_id": self.worker_session_id,
                "started_at": utcnow_iso()}  # fmt: skip
        payload = json.dumps(info).encode("utf-8")
        os.lseek(fd, 1, os.SEEK_SET)
        os.write(fd, payload)
        os.ftruncate(fd, 1 + len(payload))
        os.fsync(fd)
        self._fd = fd
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        with contextlib.suppress(OSError):
            os.lseek(fd, 0, os.SEEK_SET)
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
