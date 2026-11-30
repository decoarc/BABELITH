"""Fake persistent ASR engine for supervisor/worker tests (spec §6.3, §14). Stdlib only.

Behaviour comes from ``load.payload["behavior"]``; request numbers are 1-based.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
import rt_protocol  # noqa: E402

rt_protocol.isolate_channel()

_GRANDCHILD = (
    "import signal, sys, time\n"
    "for s in ('SIGTERM', 'SIGINT', 'SIGBREAK'):\n"
    "    if hasattr(signal, s): signal.signal(getattr(signal, s), signal.SIG_IGN)\n"
    "time.sleep(600)\n"
)


class FakeASR:
    def __init__(self) -> None:
        self.behavior: dict[str, Any] = {}
        self.n = 0

    def load(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.behavior = dict(payload.get("behavior") or {})
        meta: dict[str, Any] = {"engine_version": "1", "device": "cpu", "vram_mb": 0}
        time.sleep(float(self.behavior.get("load_delay_ms", 0)) / 1000)
        if self.behavior.get("spawn_grandchild"):
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            child = subprocess.Popen(
                [sys.executable, "-c", _GRANDCHILD],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
            meta["grandchild_pid"] = child.pid
        return meta

    def _on(self, key: str) -> bool:
        return self.behavior.get(key) == self.n

    def handle(
        self, payload: dict[str, Any], progress: Callable[[float, str], None]
    ) -> dict[str, Any]:
        self.n += 1
        b = self.behavior
        if b.get("pollute_stdout"):
            print(f"noise from print, request {self.n}")
            os.write(1, b"noise from raw fd 1\n")
        if self._on("corrupt_channel_on"):
            rt_protocol.channel().write(b"garbage\n")
        if self._on("crash_on"):
            os._exit(17)
        if self._on("freeze_on"):
            rt_protocol.stop_heartbeat()
            time.sleep(3600)
        if self._on("hang_on"):
            time.sleep(3600)
        for code, n in (b.get("fail_code_on") or {}).items():
            if n == self.n:
                raise rt_protocol.EngineFailure(code, f"falha simulada {code}")
        delay_s = float(b.get("delay_ms", 0)) / 1000
        t0 = time.monotonic()
        while time.monotonic() - t0 < delay_s:
            progress(min(1.0, (time.monotonic() - t0) / delay_s), "fake")
            time.sleep(0.1)
        return self._transcribe(payload)

    def _transcribe(self, payload: dict[str, Any]) -> dict[str, Any]:
        audio = Path(payload["audio_path"])
        out = Path(payload["output_path"])
        try:
            with wave.open(str(audio), "rb") as w:
                duration_ms = round(w.getnframes() * 1000 / w.getframerate())
        except (OSError, EOFError, wave.Error) as e:
            raise rt_protocol.EngineFailure("INVALID_INPUT", f"áudio ilegível: {e}") from e
        segments: list[dict[str, Any]] = []
        start = 0
        while start < duration_ms:
            end = min(start + 2000, duration_ms)
            segments.append({"start_ms": start, "end_ms": end, "text": f"fake {len(segments)}"})
            start = end
        result = {
            "schema_version": 1, "engine_id": "fake_asr", "engine_version": "1",
            "model_id": "fake", "model_revision": "0", "device": "cpu", "compute_type": None,
            "params": payload.get("params") or {}, "language_detected": None,
            "language_probability": None, "audio_duration_ms": duration_ms,
            "timing_granularity": "segment", "load_s": 0.0, "infer_s": 0.0,
            "segments": segments,
        }  # fmt: skip
        tmp = out.with_name(out.name + ".partial")
        tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, out)
        return {
            "output_path": str(out),
            "segments": len(segments),
            "audio_duration_ms": duration_ms,
        }


if __name__ == "__main__":
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, signal.SIG_DFL)
    raise SystemExit(rt_protocol.serve(FakeASR()))
