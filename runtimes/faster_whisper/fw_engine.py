"""Persistent faster-whisper runtime (spec §5.2, §6.3, ADR 0004).

Loads the model once, then serves ``transcribe`` (one chunk: reads only its ``read_ms`` window
of the 16 kHz WAV, computes Silero speech regions, returns absolute-ms segments) and
``detect_language`` requests over the JSONL protocol until ``shutdown``.
Error messages never contain transcribed text.
"""

from __future__ import annotations

import json
import os
import sys
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rt_protocol  # noqa: E402

rt_protocol.isolate_channel()  # before any AI import: libraries may print to stdout

import _cuda_dlls  # noqa: E402

_cuda_dlls.register()

import fw_core  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402
from faster_whisper import __version__ as fw_version  # noqa: E402
from faster_whisper.vad import VadOptions, get_speech_timestamps  # noqa: E402

Failure = rt_protocol.EngineFailure


def _write(out: Path, data: dict[str, Any]) -> None:
    tmp = out.with_name(out.name + ".partial")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, out)


def _wav_duration_ms(path: str) -> int:
    with wave.open(path, "rb") as w:
        return w.getnframes() * 1000 // w.getframerate()


class FasterWhisperEngine:
    def __init__(self) -> None:
        self.model: WhisperModel | None = None
        self.meta: dict[str, Any] = {}

    def load(self, payload: dict[str, Any]) -> dict[str, Any]:
        model_path = str(payload.get("model_path") or "")
        if not model_path or not (Path(model_path) / "model.bin").is_file():
            raise Failure("MODEL_NOT_INSTALLED", f"pesos ausentes em {model_path or '<vazio>'}")
        device = str(payload.get("device") or "cuda")
        compute_type = str(payload.get("compute_type") or "int8_float16")
        t0 = time.perf_counter()
        try:
            self.model = WhisperModel(model_path, device=device, compute_type=compute_type)
        except Exception as e:  # noqa: BLE001 - classify for the supervisor
            if fw_core.is_oom(e):
                raise Failure("OOM", f"sem memória ao carregar o modelo: {e}") from e
            raise Failure("ENGINE_INCOMPATIBLE", f"falha ao carregar o modelo: {e}") from e
        self.meta = {
            "engine_version": fw_version,
            "model_id": payload.get("model_id"),
            "model_revision": payload.get("model_revision"),
            "device": device,
            "compute_type": compute_type,
            "load_s": round(time.perf_counter() - t0, 3),
        }
        return dict(self.meta)

    def handle(
        self, payload: dict[str, Any], progress: Callable[[float, str], None]
    ) -> dict[str, Any]:
        try:
            if payload.get("kind") == "detect_language":
                return self._detect(payload)
            return self._transcribe(payload, progress)
        except Failure:
            raise
        except (ValueError, EOFError, wave.Error, OSError) as e:
            if fw_core.is_oom(e):
                raise Failure("OOM", "CUDA sem memória durante a transcrição") from e
            raise Failure("INVALID_INPUT", f"áudio ilegível: {type(e).__name__}: {e}") from e
        except Exception as e:  # noqa: BLE001
            if fw_core.is_oom(e):
                raise Failure("OOM", "CUDA sem memória durante a transcrição") from e
            raise Failure("UNKNOWN", f"{type(e).__name__} na inferência") from e

    def _transcribe(
        self, payload: dict[str, Any], progress: Callable[[float, str], None]
    ) -> dict[str, Any]:
        assert self.model is not None
        audio_path = str(payload["audio_path"])
        lo, hi = (int(x) for x in payload["read_ms"])
        duration_ms = _wav_duration_ms(audio_path)
        hi = min(hi, duration_ms)
        params: dict[str, Any] = dict(payload.get("params") or {})
        language = payload.get("language")
        t0 = time.perf_counter()
        audio = fw_core.read_window(audio_path, lo, hi)
        progress(0.0, "vad")
        vad_opts = VadOptions(**dict(params.get("vad_parameters") or {}))
        stamps = get_speech_timestamps(audio, vad_opts) if len(audio) else []
        speech = fw_core.speech_to_abs_ms(stamps, lo, hi)
        segments_out: list[dict[str, Any]] = []
        info_lang: str | None = language
        info_prob: float | None = None
        if len(audio):
            kwargs = fw_core.transcribe_kwargs(params, language)
            word_ts = bool(kwargs.get("word_timestamps", False))
            segments, info = self.model.transcribe(audio, **kwargs)
            span_s = max(1e-3, (hi - lo) / 1000)
            for seg in segments:
                a, b = fw_core.to_abs(seg.start, seg.end, lo, hi)
                words = None
                if word_ts and seg.words:
                    words = []
                    for w in seg.words:
                        wa, wb = fw_core.to_abs(w.start, w.end, lo, hi)
                        words.append({"start_ms": wa, "end_ms": wb, "word": w.word,
                                      "probability": w.probability})  # fmt: skip
                segments_out.append({
                    "start_ms": a, "end_ms": b, "text": seg.text,
                    "avg_logprob": seg.avg_logprob, "compression_ratio": seg.compression_ratio,
                    "no_speech_prob": seg.no_speech_prob, "words": words,
                })  # fmt: skip
                progress(min(1.0, seg.end / span_s), "asr")
            info_lang, info_prob = info.language, info.language_probability
            granularity = "word" if word_ts else "segment"
        else:
            granularity = "segment"
        segments_out.sort(key=lambda d: (d["start_ms"], d["end_ms"]))
        infer_s = round(time.perf_counter() - t0, 3)
        out = Path(payload["output_path"])
        _write(out, {
            "schema_version": 1, "engine_id": "faster_whisper", "engine_version": fw_version,
            "model_id": self.meta.get("model_id") or "unknown",
            "model_revision": self.meta.get("model_revision") or "unknown",
            "device": self.meta.get("device", "cuda"),
            "compute_type": self.meta.get("compute_type"),
            "params": {k: v for k, v in params.items() if k != "behavior"},
            "language_detected": info_lang, "language_probability": info_prob,
            "audio_duration_ms": duration_ms, "timing_granularity": granularity,
            "load_s": self.meta.get("load_s", 0.0), "infer_s": infer_s,
            "segments": segments_out, "window_ms": [lo, hi],
            "speech_ms": [list(x) for x in speech],
        })  # fmt: skip
        return {"output_path": str(out), "segments": len(segments_out),
                "audio_duration_ms": duration_ms}  # fmt: skip

    def _detect(self, payload: dict[str, Any]) -> dict[str, Any]:
        assert self.model is not None
        audio_path = str(payload["audio_path"])
        samples: list[dict[str, Any]] = []
        for a, b in payload["samples_ms"]:
            audio = fw_core.read_window(audio_path, int(a), int(b))
            if not len(audio):
                continue
            lang, prob, _ = self.model.detect_language(audio)
            samples.append({"window_ms": [int(a), int(b)], "language": lang,
                            "probability": float(prob)})  # fmt: skip
        out = Path(payload["output_path"])
        _write(out, {"schema_version": 1, "samples": samples})
        return {"output_path": str(out), "samples": len(samples)}


if __name__ == "__main__":
    raise SystemExit(rt_protocol.serve(FasterWhisperEngine()))
