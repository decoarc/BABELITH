"""Invoke an isolated engine runtime as a subprocess with JSON request/response files.

M0 uses one subprocess per call. The persistent JSONL runtime and the Windows Job Object
(ADR 017) arrive in M1.
"""

import contextlib
import json
import os
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import psutil

STDERR_TAIL_CHARS = 4000


class RuntimeInvocationError(Exception):
    """Base class for runtime invocation failures."""


class RuntimeTimeout(RuntimeInvocationError):
    def __init__(self, timeout_s: float, stderr_tail: str) -> None:
        super().__init__(f"runtime excedeu {timeout_s:g} s\n{stderr_tail}")
        self.timeout_s = timeout_s
        self.stderr_tail = stderr_tail


class RuntimeCrashed(RuntimeInvocationError):
    def __init__(self, returncode: int, stderr_tail: str) -> None:
        super().__init__(f"runtime saiu com código {returncode}\n{stderr_tail}")
        self.returncode = returncode
        self.stderr_tail = stderr_tail


class RuntimeOutputInvalid(RuntimeInvocationError):
    def __init__(self, reason: str, stderr_tail: str = "") -> None:
        super().__init__(f"saída do runtime inválida: {reason}\n{stderr_tail}")
        self.reason = reason
        self.stderr_tail = stderr_tail


@dataclass(frozen=True)
class RuntimeResult:
    output: dict[str, Any]
    wall_s: float
    stderr_log: Path
    pid: int


def build_runtime_env(workspace: Path, base_env: Mapping[str, str]) -> dict[str, str]:
    env = dict(base_env)
    env.pop("VIRTUAL_ENV", None)  # the core's venv must never leak into a runtime's
    env.update(
        {
            "HF_HOME": str(workspace / "models" / "hf"),
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "BABELITH_LOG_DIR": str(workspace / "logs" / "runtimes"),
        }
    )
    return env


def default_launcher(runtimes_root: Path, runtime: str) -> list[str]:
    return ["uv", "run", "--project", str(runtimes_root / runtime), "--frozen", "python"]


def _tail(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-STDERR_TAIL_CHARS:]


def kill_tree(pid: int) -> None:
    """Kill a process and all of its descendants, children first."""
    try:
        parent = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return
    procs = parent.children(recursive=True)
    for p in [*reversed(procs), parent]:
        with contextlib.suppress(psutil.NoSuchProcess):
            p.kill()
    psutil.wait_procs([*procs, parent], timeout=10)  # pyright: ignore[reportUnknownMemberType]


def run_runtime(
    runtime: str,
    script: str,
    request: Mapping[str, Any],
    work_dir: Path,
    workspace: Path,
    timeout_s: float,
    runtimes_root: Path,
    launcher: Sequence[str] | None = None,
    on_start: Callable[[int], None] | None = None,
) -> RuntimeResult:
    work_dir.mkdir(parents=True, exist_ok=True)
    req_path = work_dir / "request.json"
    out_path = work_dir / "out.json"
    stderr_log = work_dir / "stderr.log"
    out_path.unlink(missing_ok=True)
    req_path.write_text(json.dumps(dict(request), ensure_ascii=False), encoding="utf-8")

    cmd = [
        *(launcher if launcher is not None else default_launcher(runtimes_root, runtime)),
        str(runtimes_root / runtime / script),
        "--request",
        str(req_path),
        "--out",
        str(out_path),
    ]
    env = build_runtime_env(workspace, os.environ)
    start = time.perf_counter()
    with stderr_log.open("wb") as log:
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                env=env,
                cwd=str(work_dir),
            )
        except FileNotFoundError as e:
            raise RuntimeCrashed(-1, f"launcher não encontrado: {cmd[0]} ({e})") from e
        if on_start is not None:
            on_start(proc.pid)
        try:
            returncode = proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            kill_tree(proc.pid)
            proc.wait()
            log.flush()
            raise RuntimeTimeout(timeout_s, _tail(stderr_log)) from None
    wall_s = time.perf_counter() - start

    if returncode != 0:
        raise RuntimeCrashed(returncode, _tail(stderr_log))
    if not out_path.exists():
        raise RuntimeOutputInvalid("arquivo de saída ausente", _tail(stderr_log))
    try:
        loaded: object = json.loads(out_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise RuntimeOutputInvalid(f"JSON inválido ({e})", _tail(stderr_log)) from e
    if not isinstance(loaded, dict):
        raise RuntimeOutputInvalid("saída não é um objeto JSON", _tail(stderr_log))
    return RuntimeResult(
        output=cast(dict[str, Any], loaded), wall_s=wall_s, stderr_log=stderr_log, pid=proc.pid
    )
