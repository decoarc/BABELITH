"""Process trees that die together (spec §6.3): Windows Job Object or a POSIX session.

On Windows the child is assigned to a Job Object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE right
after ``Popen``. Our runtime bootstrap creates no children before receiving ``load``, so the
assignment cannot race with a grandchild; later grandchildren inherit the job (Windows 8+).
When the owning process dies for any reason, the OS closes the job handle and kills the tree.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import IO, Any

import psutil

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _BasicLimit(ctypes.Structure):
        _fields_ = [  # noqa: RUF012
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IoCounters(ctypes.Structure):
        _fields_ = [  # noqa: RUF012
            (name, ctypes.c_uint64)
            for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
            )
        ]  # fmt: skip

    class _ExtendedLimit(ctypes.Structure):
        _fields_ = [  # noqa: RUF012
            ("BasicLimitInformation", _BasicLimit),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _JobObjectExtendedLimitInformation = 9
    _KILL_ON_JOB_CLOSE = 0x2000
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001

    _k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
    ]  # fmt: skip
    _k32.SetInformationJobObject.restype = wintypes.BOOL
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.AssignProcessToJobObject.restype = wintypes.BOOL
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.TerminateJobObject.restype = wintypes.BOOL
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL

    def _win_error(what: str) -> OSError:
        return OSError(ctypes.get_last_error(), f"{what} falhou")

    def _create_kill_on_close_job() -> int:
        job = _k32.CreateJobObjectW(None, None)
        if not job:
            raise _win_error("CreateJobObjectW")
        info = _ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        ok = _k32.SetInformationJobObject(
            job, _JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info)
        )
        if not ok:
            _k32.CloseHandle(job)
            raise _win_error("SetInformationJobObject")
        return int(job)

    def _assign(job: int, pid: int) -> None:
        h = _k32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid)
        if not h:
            raise _win_error("OpenProcess")
        try:
            if not _k32.AssignProcessToJobObject(job, h):
                raise _win_error("AssignProcessToJobObject")
        finally:
            _k32.CloseHandle(h)


_CREATIONFLAGS = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def _descendants(pid: int) -> list[psutil.Process]:
    try:
        root = psutil.Process(pid)
        return [root, *root.children(recursive=True)]
    except psutil.NoSuchProcess:
        return []


def _wait_gone(procs: Iterable[psutil.Process], timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    pending = list(procs)
    while pending and time.monotonic() < deadline:
        _, pending = psutil.wait_procs(pending, timeout=0.2)  # pyright: ignore[reportUnknownMemberType]
    for p in pending:
        with contextlib.suppress(psutil.NoSuchProcess):
            p.kill()


class ProcessTree:
    def __init__(self, popen: subprocess.Popen[bytes], job: int | None) -> None:
        self.popen = popen
        self._job = job
        try:
            self.create_time = psutil.Process(popen.pid).create_time()
        except psutil.NoSuchProcess:
            self.create_time = 0.0
        self._killed = False
        self._kill_lock = threading.Lock()

    @property
    def pid(self) -> int:
        return self.popen.pid

    @classmethod
    def spawn(
        cls,
        cmd: Sequence[str],
        env: Mapping[str, str],
        cwd: Path,
        stderr_path: Path,
        *,
        pipes: bool = True,
    ) -> ProcessTree:
        """``pipes=False``: no stdin, stdout goes to the log too (long-lived children)."""
        stderr_path.parent.mkdir(parents=True, exist_ok=True)
        with stderr_path.open("ab") as err:
            popen: subprocess.Popen[bytes] = subprocess.Popen(
                list(cmd),
                stdin=subprocess.PIPE if pipes else subprocess.DEVNULL,
                stdout=subprocess.PIPE if pipes else err,
                stderr=err,
                env=dict(env),
                cwd=str(cwd),
                creationflags=_CREATIONFLAGS,
                start_new_session=sys.platform != "win32",
            )
        job: int | None = None
        if sys.platform == "win32":
            try:
                job = _create_kill_on_close_job()
                _assign(job, popen.pid)
            except OSError:
                popen.kill()
                popen.wait()
                if job is not None:
                    _k32.CloseHandle(job)
                raise
        return cls(popen, job)

    def alive(self) -> bool:
        return self.popen.poll() is None

    def kill_all(self, timeout_s: float = 10) -> None:
        with self._kill_lock:  # watcher thread (cancel) and main thread may race here
            if self._killed:
                return
            self._killed = True
            self._kill_locked(timeout_s)

    def _kill_locked(self, timeout_s: float) -> None:
        procs = _descendants(self.pid)
        if sys.platform == "win32":
            if self._job is not None:
                _k32.TerminateJobObject(self._job, 1)
                _k32.CloseHandle(self._job)
                self._job = None
        else:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.pid, signal.SIGTERM)
            _, alive = psutil.wait_procs(procs, timeout=min(3.0, timeout_s))  # pyright: ignore[reportUnknownMemberType]
            if alive:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(self.pid, signal.SIGKILL)
        _wait_gone(procs, timeout_s)
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.popen.wait(timeout=timeout_s)
        stream: IO[bytes] | None
        for stream in (self.popen.stdin, self.popen.stdout):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()


def kill_registered(entries: list[dict[str, Any]]) -> int:
    """Kill registered runtimes whose PID still belongs to the same process (create_time)."""
    killed = 0
    for e in entries:
        try:
            proc = psutil.Process(int(e["pid"]))
            if abs(proc.create_time() - float(e["create_time"])) > 0.01:
                continue
        except (psutil.NoSuchProcess, KeyError, ValueError):
            continue
        procs = _descendants(proc.pid)
        for p in reversed(procs):
            with contextlib.suppress(psutil.NoSuchProcess):
                p.kill()
        _wait_gone(procs, 10)
        killed += 1
    return killed
