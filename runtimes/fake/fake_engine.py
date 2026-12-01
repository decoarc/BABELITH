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
        if self.behavior.get("fail_load"):
            code = str(self.behavior["fail_load"])
            raise rt_protocol.EngineFailure(code, f"falha simulada no load: {code}")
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
        return self._dispatch(payload)

    def _dispatch(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("kind") == "detect_language":
            return self._detect(payload)
        return self._transcribe(payload)

    @staticmethod
    def _duration_ms(audio: Path) -> int:
        try:
            with wave.open(str(audio), "rb") as w:
                return round(w.getnframes() * 1000 / w.getframerate())
        except (OSError, EOFError, wave.Error) as e:
            raise rt_protocol.EngineFailure("INVALID_INPUT", f"áudio ilegível: {e}") from e

    def _silent(self) -> list[tuple[int, int]]:
        return [(int(a), int(b)) for a, b in self.behavior.get("silent_ms") or []]

    def _speech(self, lo: int, hi: int) -> list[tuple[int, int]]:
        """``[lo, hi)`` minus the configured silent regions."""
        out: list[tuple[int, int]] = []
        cursor = lo
        for a, b in sorted(self._silent()):
            if b <= cursor or a >= hi:
                continue
            if a > cursor:
                out.append((cursor, a))
            cursor = max(cursor, b)
        if cursor < hi:
            out.append((cursor, hi))
        return out

    _INJECT_TEXT = {
        "repeat": "isto é isto é isto é isto é",
        "in_silence": "texto inventado no silêncio",
        "phantom": "thanks for watching",
        "out_of_window": "fora da janela",
    }

    def _transcribe(self, payload: dict[str, Any]) -> dict[str, Any]:
        audio = Path(payload["audio_path"])
        out = Path(payload["output_path"])
        duration_ms = self._duration_ms(audio)
        lo, hi = (int(x) for x in payload["read_ms"])
        hi = min(hi, duration_ms)
        speech = self._speech(lo, hi)
        segments: list[dict[str, Any]] = []
        for k in range(lo // 2000, (hi + 1999) // 2000):
            a, b = max(lo, k * 2000), min(hi, (k + 1) * 2000)
            mid = (a + b) // 2
            if b > a and any(s <= mid < e for s, e in speech):
                segments.append({"start_ms": a, "end_ms": b, "text": f"fake {k}"})
        for inj in self.behavior.get("inject") or []:
            at, kind = int(inj["at_ms"]), str(inj["kind"])
            if not lo <= at < hi:
                continue
            a, b = (hi - 500, hi + 700) if kind == "out_of_window" else (at, min(hi, at + 1500))
            segments = [x for x in segments if not a <= (x["start_ms"] + x["end_ms"]) // 2 < b]
            segments.append({"start_ms": a, "end_ms": b, "text": self._INJECT_TEXT[kind]})
        segments.sort(key=lambda x: (x["start_ms"], x["end_ms"]))
        result = {
            "schema_version": 1, "engine_id": "fake_asr", "engine_version": "1",
            "model_id": "fake", "model_revision": "0", "device": "cpu", "compute_type": None,
            "params": payload.get("params") or {},
            "language_detected": payload.get("language") or self.behavior.get("language", "en"),
            "language_probability": 0.99, "audio_duration_ms": duration_ms,
            "timing_granularity": "segment", "load_s": 0.0, "infer_s": 0.0,
            "segments": segments, "window_ms": [lo, hi], "speech_ms": [list(x) for x in speech],
        }  # fmt: skip
        self._write(out, result)
        return {
            "output_path": str(out),
            "segments": len(segments),
            "audio_duration_ms": duration_ms,
        }

    def _detect(self, payload: dict[str, Any]) -> dict[str, Any]:
        out = Path(payload["output_path"])
        self._duration_ms(Path(payload["audio_path"]))
        answers = self.behavior.get("detect") or []
        samples = []
        for i, (a, b) in enumerate(payload["samples_ms"]):
            ans = answers[i] if i < len(answers) else {"language": "en", "probability": 0.95}
            samples.append({"window_ms": [a, b], "language": ans["language"],
                            "probability": ans["probability"]})  # fmt: skip
        self._write(out, {"schema_version": 1, "samples": samples})
        return {"output_path": str(out), "samples": len(samples)}

    @staticmethod
    def _write(out: Path, data: dict[str, Any]) -> None:
        tmp = out.with_name(out.name + ".partial")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, out)


if __name__ == "__main__":
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, signal.SIG_DFL)
    raise SystemExit(rt_protocol.serve(FakeASR()))
