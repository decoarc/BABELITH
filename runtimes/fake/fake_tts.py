"""Fake persistent TTS engine for worker tests (ADR 0006).

Launcher ``core`` (reuses the core's PT-BR syllable counter). Writes a 24 kHz sine per item:
``syllables / rate_sps`` seconds (behaviour ``rate_sps``, default 6.0), or ``target_ms`` when
given (``duration_control``; behaviour ``ignore_target: true`` disobeys it). Per-item
injections, lists of item ids: ``empty_on`` (0 samples), ``clip_on`` (full-scale square),
``silent_on`` (zeros). ``extra_samples: k`` appends k samples to every non-empty take (a
length that is not a whole number of ms, like a real 24 kHz engine). ``fail_attempts: n`` limits them to attempts ``0..n-1``.
``crash_once_after: k`` kills the process after writing k takes (once per out_dir). The
process-level behaviours of ``FakeASR`` (crash_on, fail_code_on, delay_ms, ...) apply too.
"""

from __future__ import annotations

import math
import os
import signal
import struct
import sys
import wave
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
import rt_protocol  # noqa: E402
from fake_engine import FakeASR  # noqa: E402

from babelith.adaptation.speech import count_syllables_pt  # noqa: E402

SR = 24_000
FAKE_RATE_SPS = 6.0


def _write_wav(path: Path, ms: int, kind: str, extra: int = 0) -> None:
    n = SR * ms // 1000 + (extra if ms > 0 else 0)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        frames = bytearray()
        for i in range(n):
            if kind == "silent":
                v = 0
            elif kind == "clip":
                v = 32767 if (i // 40) % 2 == 0 else -32768
            else:
                v = int(0.3 * 32767 * math.sin(2 * math.pi * 220 * i / SR))
            frames += struct.pack("<h", v)
        w.writeframes(bytes(frames))


class FakeTTS(FakeASR):
    def _dispatch(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("kind") != "tts":
            raise rt_protocol.EngineFailure("INVALID_INPUT", "fake_tts só sintetiza")
        attempt = int(payload.get("attempt", 0))
        limit = self.behavior.get("fail_attempts")
        inject = limit is None or attempt < int(limit)
        out_dir = Path(payload["out_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        items: list[dict[str, Any]] = []
        for it in payload["items"]:
            iid = str(it["id"])
            rate = float(self.behavior.get("rate_sps") or FAKE_RATE_SPS)
            target = None if self.behavior.get("ignore_target") else it.get("target_ms")
            ms = target or round(count_syllables_pt(it["text"]) / rate * 1000)
            kind = "tone"
            if self._hit("empty_on", iid, inject):
                ms = 0
            elif self._hit("clip_on", iid, inject):
                kind = "clip"
            elif self._hit("silent_on", iid, inject):
                kind = "silent"
            wav = out_dir / f"{it.get('file') or iid}.wav"
            tmp = wav.with_name(f"{wav.stem}.{os.getpid()}.partial.wav")
            _write_wav(tmp, int(ms), kind, int(self.behavior.get("extra_samples") or 0))
            os.replace(tmp, wav)
            items.append({"id": iid, "wav_path": str(wav), "sample_rate": SR})
            crash_after = self.behavior.get("crash_once_after")
            marker = out_dir / ".fake_crashed"
            if crash_after is not None and len(items) == int(crash_after) and not marker.exists():
                marker.write_text("1", encoding="utf-8")
                os._exit(1)  # simulated kill mid-batch (first process only)
        out = Path(payload["output_path"])
        self._write(out, {
            "schema_version": 1, "engine_id": "fake_tts", "model_id": "fake",
            "model_revision": "0", "supports_duration_control": True, "load_s": 0.0,
            "infer_s": 0.0, "items": items, "warnings": [], "synthesized": len(items),
        })  # fmt: skip
        return {"output_path": str(out), "items": len(items)}

    def _hit(self, key: str, item_id: str, inject: bool) -> bool:
        return inject and item_id in (self.behavior.get(key) or [])


if __name__ == "__main__":
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, signal.SIG_DFL)
    raise SystemExit(rt_protocol.serve(FakeTTS()))
