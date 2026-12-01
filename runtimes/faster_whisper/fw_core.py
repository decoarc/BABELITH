"""Pure helpers of the faster-whisper runtime: stdlib + numpy only (tested from the core venv)."""

from __future__ import annotations

import wave
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

SAMPLE_RATE = 16_000

# ADR 0004 §5: protected defaults (M0 profile (c)); the profile may override any of them.
DEFAULTS: dict[str, Any] = {
    "condition_on_previous_text": False,
    "vad_filter": True,
    "temperature": [0.0, 0.2, 0.4, 0.6, 0.8, 1.0],
    "compression_ratio_threshold": 2.4,
    "log_prob_threshold": -1.0,
    "no_speech_threshold": 0.6,
    "beam_size": 5,
}
# load-time or core-only keys, never passed to transcribe()
_NOT_TRANSCRIBE = {"model", "compute_type", "device", "batched", "batch_size", "behavior",
                   "initial_prompt", "language", "task"}  # fmt: skip
_OOM_MARKERS = ("out of memory", "cuda_error_out_of_memory", "cudaerrormemoryallocation")


def read_window(wav_path: str, start_ms: int, end_ms: int) -> np.ndarray:
    """Float32 mono samples of ``[start_ms, end_ms)`` read by seeking (bounded RAM)."""
    with wave.open(wav_path, "rb") as w:
        fmt = (w.getframerate(), w.getnchannels(), w.getsampwidth())
        if fmt != (SAMPLE_RATE, 1, 2):
            raise ValueError(
                f"esperado WAV 16 kHz mono PCM16, recebido {fmt[0]} Hz, {fmt[1]} canais, "
                f"{8 * fmt[2]} bits"
            )
        total = w.getnframes()
        first = min(total, start_ms * SAMPLE_RATE // 1000)
        last = min(total, end_ms * SAMPLE_RATE // 1000)
        w.setpos(first)
        data = w.readframes(max(0, last - first))
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


def to_abs(start_s: float, end_s: float, read_start_ms: int, read_end_ms: int) -> tuple[int, int]:
    """Window-relative seconds → absolute WAV ms, clamped to the read window."""

    def clamp(ms: int) -> int:
        return max(read_start_ms, min(read_end_ms, ms))

    a = clamp(read_start_ms + round(start_s * 1000))
    return a, max(a, clamp(read_start_ms + round(end_s * 1000)))


def speech_to_abs_ms(
    stamps: Sequence[Mapping[str, int]], read_start_ms: int, read_end_ms: int
) -> list[tuple[int, int]]:
    """Silero speech timestamps (in samples, window-relative) → absolute ms intervals."""
    out: list[tuple[int, int]] = []
    for st in stamps:
        a = min(read_end_ms, read_start_ms + st["start"] * 1000 // SAMPLE_RATE)
        b = min(read_end_ms, read_start_ms + st["end"] * 1000 // SAMPLE_RATE)
        if b > a:
            out.append((a, b))
    return out


def is_oom(exc: BaseException) -> bool:
    text = str(exc).lower()
    return isinstance(exc, MemoryError) or any(m in text for m in _OOM_MARKERS)


def transcribe_kwargs(params: Mapping[str, Any], language: str | None) -> dict[str, Any]:
    """Arguments for ``WhisperModel.transcribe``: protected defaults, profile overrides, the
    per-language initial prompt, and always ``task="transcribe"`` (spec §5.2)."""
    kw: dict[str, Any] = {**DEFAULTS}
    kw.update({k: v for k, v in params.items() if k not in _NOT_TRANSCRIBE})
    kw["task"] = "transcribe"
    kw["language"] = language
    prompts = params.get("initial_prompt")
    if isinstance(prompts, Mapping) and language is not None:
        prompt = prompts.get(language)  # pyright: ignore[reportUnknownMemberType]
        if prompt:
            kw["initial_prompt"] = str(prompt)  # pyright: ignore[reportUnknownArgumentType]
    return kw
