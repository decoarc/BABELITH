"""Persistent runtime side of the JSONL engine protocol (spec §6.3, ADR 017). Stdlib only.

Usage in a runtime entry script, BEFORE importing any AI library::

    import rt_protocol
    rt_protocol.isolate_channel()
    import heavy_library  # may print freely: stdout now goes to stderr
    raise SystemExit(rt_protocol.serve(MyHandler()))
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from collections.abc import Callable
from typing import Any, BinaryIO, Protocol

PROTOCOL_VERSION = 1

_channel: BinaryIO | None = None
_write_lock = threading.Lock()
_heartbeat_stop = threading.Event()


class EngineFailure(Exception):
    """Typed failure reported to the supervisor as an ``error`` message."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class Handler(Protocol):
    def load(self, payload: dict[str, Any]) -> dict[str, Any]: ...

    def handle(
        self, payload: dict[str, Any], progress: Callable[[float, str], None]
    ) -> dict[str, Any]: ...


def isolate_channel() -> BinaryIO:
    """Keep the original stdout fd for the protocol; route fd 1 and sys.stdout to stderr."""
    global _channel
    if _channel is not None:
        return _channel
    sys.stdout.flush()
    proto_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    _channel = os.fdopen(proto_fd, "wb", buffering=0)
    return _channel


def channel() -> BinaryIO:
    if _channel is None:
        raise RuntimeError("isolate_channel() não foi chamado")
    return _channel


def send(msg_type: str, request_id: str | None, payload: dict[str, Any]) -> None:
    line = json.dumps(
        {
            "protocol_version": PROTOCOL_VERSION,
            "request_id": request_id,
            "type": msg_type,
            "payload": payload,
        },
        ensure_ascii=False,
    )
    data = (line + "\n").encode("utf-8")
    with _write_lock:
        channel().write(data)


def stop_heartbeat() -> None:
    _heartbeat_stop.set()


def _heartbeat_loop(interval_s: float) -> None:
    while not _heartbeat_stop.wait(interval_s):
        send("heartbeat", None, {"ts": time.time()})


def serve(handler: Handler) -> int:
    isolate_channel()
    loaded = False
    for raw in sys.stdin.buffer:
        try:
            msg = json.loads(raw.decode("utf-8"))
            msg_type = msg["type"]
            rid = msg.get("request_id")
            payload: dict[str, Any] = msg.get("payload") or {}
        except (ValueError, KeyError, TypeError):
            print(f"rt_protocol: linha inválida no stdin: {raw[:200]!r}", file=sys.stderr)
            return 2
        if msg_type == "shutdown":
            stop_heartbeat()
            send("shutdown", rid, {})
            return 0
        if msg_type == "load" and not loaded:
            try:
                meta = handler.load(payload)
            except EngineFailure as e:  # typed load failure: report it, then exit
                send("error", rid, {"code": e.code, "message": e.message})
                return 3
            loaded = True
            send("ready", rid, meta)
            interval = float(payload.get("heartbeat_s", 10))
            threading.Thread(target=_heartbeat_loop, args=(interval,), daemon=True).start()
            continue
        if msg_type == "request" and loaded:

            def progress(fraction: float, note: str = "", _rid: str | None = rid) -> None:
                send("progress", _rid, {"fraction": fraction, "note": note})

            try:
                send("result", rid, handler.handle(payload, progress))
            except EngineFailure as e:
                send("error", rid, {"code": e.code, "message": e.message})
            except Exception as e:  # noqa: BLE001 - every failure must reach the supervisor
                traceback.print_exc(file=sys.stderr)
                send("error", rid, {"code": "UNKNOWN", "message": f"{type(e).__name__}: {e}"})
            continue
        send("error", rid, {"code": "INVALID_INPUT", "message": f"mensagem inesperada: {msg_type}"})
    stop_heartbeat()
    return 0
