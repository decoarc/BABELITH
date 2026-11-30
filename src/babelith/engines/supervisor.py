"""Persistent engine runtime supervisor (spec §6.3, ADR 017).

One subprocess per engine, loaded once, many requests. A reader thread decodes the JSONL
channel; the caller's thread runs the watchdog: "alive and progressing", "alive without
progress past the stall timeout" (TIMEOUT) and "dead" (exit, EOF or missed heartbeats).
"""

from __future__ import annotations

import contextlib
import json
import os
import queue
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from babelith.bench.sampler import nvidia_smi_memory_used_mb, wait_for_vram_release
from babelith.config.settings import ExecutionSettings
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import new_id
from babelith.engines.contracts import EngineDescriptor
from babelith.engines.protocol import PROTOCOL_VERSION, Message, ProtocolError, decode, encode
from babelith.infrastructure.proc import ProcessTree, kill_registered
from babelith.infrastructure.workspace import Workspace
from babelith.runtimes.invoke import build_runtime_env, default_launcher

REPO_ROOT = Path(__file__).resolve().parents[3]
STDERR_TAIL_CHARS = 4000
_EOF = object()


class EngineError(BabelithError):
    def __init__(
        self,
        code: ErrorCode,
        message: str,
        stderr_tail: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code, message, details)
        self.stderr_tail = stderr_tail


def _read_registry(ws: Workspace) -> list[dict[str, Any]]:
    try:
        data = json.loads(ws.runtimes_registry.read_text("utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []  # pyright: ignore[reportUnknownVariableType]


def _write_registry(ws: Workspace, entries: list[dict[str, Any]]) -> None:
    tmp = ws.runtimes_registry.with_suffix(".json.partial")
    tmp.write_text(json.dumps(entries), encoding="utf-8")
    os.replace(tmp, ws.runtimes_registry)


def kill_orphans(ws: Workspace) -> int:
    """Kill runtimes left by a previous worker session (PID + create_time match)."""
    killed = kill_registered(_read_registry(ws))
    _write_registry(ws, [])
    return killed


class EngineRuntime:
    def __init__(
        self,
        desc: EngineDescriptor,
        ws: Workspace,
        settings: ExecutionSettings,
        tree: ProcessTree,
        stderr_path: Path,
        gpu_query: Callable[[], int | None],
        vram_baseline: int | None,
        clock: Callable[[], float],
        vram_poll_s: float,
        vram_timeout_s: float,
    ) -> None:
        self.desc = desc
        self.ws = ws
        self.settings = settings
        self.tree = tree
        self.stderr_path = stderr_path
        self.ready_payload: dict[str, Any] = {}
        self._gpu_query = gpu_query
        self._vram_baseline = vram_baseline
        self._clock = clock
        self._vram_poll_s = vram_poll_s
        self._vram_timeout_s = vram_timeout_s
        self._q: queue.Queue[object] = queue.Queue()
        self._cancelled = threading.Event()
        self._closed = False
        self._last_beat = clock()
        self._beats_expected = False
        threading.Thread(target=self._reader, daemon=True).start()

    @property
    def pid(self) -> int:
        return self.tree.pid

    # ----------------------------------------------------------------- lifecycle
    @classmethod
    def start(
        cls,
        desc: EngineDescriptor,
        ws: Workspace,
        settings: ExecutionSettings,
        worker_session_id: str,
        load_payload: dict[str, Any] | None = None,
        *,
        repo_root: Path = REPO_ROOT,
        gpu_query: Callable[[], int | None] = nvidia_smi_memory_used_mb,
        clock: Callable[[], float] = time.monotonic,
        vram_poll_s: float = 0.5,
        vram_timeout_s: float = 30.0,
    ) -> EngineRuntime:
        if desc.kind != "runtime" or not desc.runtime or not desc.entry:
            raise EngineError(ErrorCode.ENGINE_INCOMPATIBLE, f"{desc.engine_id} não é runtime")
        script = repo_root / "runtimes" / desc.runtime / desc.entry
        if not script.is_file():
            raise EngineError(ErrorCode.ENGINE_INCOMPATIBLE, f"script do runtime ausente: {script}")
        if desc.launcher == "core":
            cmd = [sys.executable, str(script)]
        else:
            cmd = [*default_launcher(repo_root / "runtimes", desc.runtime), str(script)]
        baseline = gpu_query() if desc.gpu else None
        log_dir = ws.logs_dir / "runtimes"
        log_dir.mkdir(parents=True, exist_ok=True)
        stderr_path = log_dir / f"{desc.engine_id}-{worker_session_id}-{new_id('rt')[-8:]}.log"
        env = build_runtime_env(ws.root, os.environ)
        try:
            tree = ProcessTree.spawn(cmd, env, ws.tmp_dir, stderr_path)
        except OSError as e:
            raise EngineError(
                ErrorCode.ENGINE_INCOMPATIBLE, f"falha ao iniciar runtime: {e}"
            ) from e
        entries = _read_registry(ws)
        entries.append(
            {
                "pid": tree.pid,
                "create_time": tree.create_time,
                "engine_id": desc.engine_id,
                "worker_session_id": worker_session_id,
            }
        )
        _write_registry(ws, entries)
        rt = cls(desc, ws, settings, tree, stderr_path, gpu_query, baseline, clock,
                 vram_poll_s, vram_timeout_s)  # fmt: skip
        payload = {"heartbeat_s": settings.engine_heartbeat_seconds, **(load_payload or {})}
        try:
            rt.ready_payload = rt._exchange("load", payload, {"ready"})
        except BaseException:
            rt._kill()
            rt._unregister()
            raise
        rt._beats_expected = True
        return rt

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.shutdown()

    def request(
        self,
        payload: dict[str, Any],
        on_progress: Callable[[float, str], None] | None = None,
    ) -> dict[str, Any]:
        return self._exchange("request", payload, {"result"}, on_progress)

    def cancel(self) -> None:
        self._cancelled.set()
        self._kill()

    def shutdown(self, grace_s: float = 10) -> None:
        if self._closed:
            return
        self._closed = True
        if self.tree.alive():
            with contextlib.suppress(OSError, ValueError):
                self._send("shutdown", None, {})
            with contextlib.suppress(Exception):
                self.tree.popen.wait(timeout=grace_s)
        self._kill()
        self._unregister()
        if self.desc.gpu and self._vram_baseline is not None:
            released = wait_for_vram_release(
                self._gpu_query,
                self._vram_baseline,
                timeout_s=self._vram_timeout_s,
                poll_s=self._vram_poll_s,
            )
            if not released:
                raise EngineError(
                    ErrorCode.ENGINE_INCOMPATIBLE,
                    f"VRAM não liberada após encerrar {self.desc.engine_id}; "
                    "verifique processos órfãos ou outros programas usando a GPU",
                )

    # ------------------------------------------------------------------ internals
    def _kill(self) -> None:
        self.tree.kill_all()

    def _unregister(self) -> None:
        entries = [e for e in _read_registry(self.ws) if e.get("pid") != self.tree.pid]
        _write_registry(self.ws, entries)

    def _stderr_tail(self) -> str:
        try:
            data = self.stderr_path.read_bytes()[-STDERR_TAIL_CHARS * 2 :]
        except OSError:
            return ""
        return data.decode("utf-8", "replace")[-STDERR_TAIL_CHARS:]

    def _reader(self) -> None:
        out = self.tree.popen.stdout
        if out is None:
            self._q.put(_EOF)
            return
        try:
            for line in out:
                try:
                    self._q.put(decode(line))
                except ProtocolError as e:
                    self._q.put(e)
                    return
        except (OSError, ValueError):
            pass
        self._q.put(_EOF)

    def _send(self, msg_type: str, rid: str | None, payload: dict[str, Any]) -> None:
        stdin = self.tree.popen.stdin
        if stdin is None:
            raise OSError("stdin do runtime fechado")
        msg = Message(protocol_version=PROTOCOL_VERSION, request_id=rid, type=msg_type,  # type: ignore[arg-type]
                      payload=payload)  # fmt: skip
        stdin.write(encode(msg))
        stdin.flush()

    def _dead(self, code: ErrorCode, why: str) -> EngineError:
        self._kill()
        rc = self.tree.popen.poll()
        exit_info = f" (exit {rc})" if rc is not None else ""
        return EngineError(
            code, f"{self.desc.engine_id}: {why}{exit_info}", stderr_tail=self._stderr_tail()
        )

    def _exchange(
        self,
        msg_type: str,
        payload: dict[str, Any],
        done: set[str],
        on_progress: Callable[[float, str], None] | None = None,
    ) -> dict[str, Any]:
        if self._cancelled.is_set():
            raise EngineError(ErrorCode.CANCELLED, f"{self.desc.engine_id}: cancelado")
        rid = new_id("req")
        try:
            self._send(msg_type, rid, payload)
        except (OSError, ValueError):
            raise self._dead(ErrorCode.UNKNOWN, "runtime morto (canal fechado)") from None
        stall = self.settings.engine_stall_timeout_seconds
        beat_limit = 3 * self.settings.engine_heartbeat_seconds
        last_progress = self._clock()
        while True:
            try:
                item = self._q.get(timeout=0.05)
            except queue.Empty:
                item = None
            now = self._clock()
            if self._cancelled.is_set():
                self._kill()
                raise EngineError(ErrorCode.CANCELLED, f"{self.desc.engine_id}: cancelado")
            if item is _EOF:
                raise self._dead(ErrorCode.UNKNOWN, "runtime morto")
            if isinstance(item, ProtocolError):
                # never echo the line: it may carry lesson text from a result payload
                raise self._dead(
                    ErrorCode.INVALID_OUTPUT,
                    f"erro de protocolo: {item.reason} ({len(item.line_preview)}+ chars)",
                )
            if isinstance(item, Message):
                self._last_beat = now
                if item.request_id == rid:
                    if item.type == "progress":
                        last_progress = now
                        if on_progress is not None:
                            on_progress(
                                float(item.payload.get("fraction", 0.0)),
                                str(item.payload.get("note", "")),
                            )
                    elif item.type in done:
                        return item.payload
                    elif item.type == "error":
                        code = item.payload.get("code", "UNKNOWN")
                        try:
                            ec = ErrorCode(code)
                        except ValueError:
                            ec = ErrorCode.UNKNOWN
                        raise EngineError(
                            ec,
                            f"{self.desc.engine_id}: {item.payload.get('message', '')}",
                            stderr_tail=self._stderr_tail(),
                        )
                continue
            if self.tree.popen.poll() is not None and self._q.empty():
                raise self._dead(ErrorCode.UNKNOWN, "runtime morto")
            if self._beats_expected and now - self._last_beat > beat_limit:
                raise self._dead(ErrorCode.UNKNOWN, "runtime morto: sem heartbeat")
            if now - last_progress > stall:
                raise self._dead(ErrorCode.TIMEOUT, f"vivo sem progresso por mais de {stall:g} s")
