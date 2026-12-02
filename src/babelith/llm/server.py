"""llama.cpp ``llama-server`` lifecycle (M0 and the M4 adaptation runtime).

Loopback only; the process tree is killed on exit.
"""

from __future__ import annotations

import os
import socket
import subprocess
import time
from pathlib import Path
from types import TracebackType

import httpx

from babelith.runtimes.invoke import kill_tree
from babelith.util.paths import default_workspace

LLAMA_BUILD = "b12847"


class LlamaServerError(RuntimeError):
    pass


def default_exe() -> Path:
    return default_workspace() / "bin" / "llama.cpp" / LLAMA_BUILD / "llama-server.exe"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class LlamaServer:
    def __init__(
        self,
        gguf: Path,
        log_path: Path,
        port: int = 8089,
        exe: Path | None = None,
        ctx_size: int = 8192,
        n_gpu_layers: int = 99,
        extra_args: list[str] | None = None,
        cmd: list[str] | None = None,
        ready_timeout_s: float = 180.0,
    ) -> None:
        self.gguf = gguf
        self.log_path = log_path
        self.port = port
        self.exe = exe or default_exe()
        self.ctx_size = ctx_size
        self.n_gpu_layers = n_gpu_layers
        self.extra_args = extra_args or []
        self._cmd = cmd
        self.ready_timeout_s = ready_timeout_s
        self._proc: subprocess.Popen[bytes] | None = None
        self.load_s: float | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def pid(self) -> int:
        if self._proc is None:
            raise LlamaServerError("servidor não iniciado")
        return self._proc.pid

    def command(self) -> list[str]:
        if self._cmd is not None:
            return self._cmd
        return [
            str(self.exe),
            "-m", str(self.gguf),
            "--host", "127.0.0.1",
            "--port", str(self.port),
            "-c", str(self.ctx_size),
            "-ngl", str(self.n_gpu_layers),
            "--no-webui",
            *self.extra_args,
        ]  # fmt: skip

    def _log_tail(self) -> str:
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
        except OSError:
            return ""

    def __enter__(self) -> LlamaServer:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        log = self.log_path.open("wb")
        env = {k: v for k, v in os.environ.items() if not k.upper().endswith("_PROXY")}
        start = time.perf_counter()
        self._proc = subprocess.Popen(
            self.command(), stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env
        )
        log.close()
        deadline = start + self.ready_timeout_s
        with httpx.Client(trust_env=False, timeout=2.0) as http:
            while True:
                if self._proc.poll() is not None:
                    raise LlamaServerError(
                        f"llama-server saiu com código {self._proc.returncode}\n{self._log_tail()}"
                    )
                try:
                    if http.get(f"{self.base_url}/health").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.perf_counter() > deadline:
                    self.stop()
                    raise LlamaServerError(f"llama-server não ficou pronto\n{self._log_tail()}")
                time.sleep(0.25)
        self.load_s = time.perf_counter() - start
        return self

    def stop(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            kill_tree(self._proc.pid)
            self._proc.wait(timeout=30)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()
