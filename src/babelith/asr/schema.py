"""ASR result contract shared by every ASR runtime (validated by the core)."""

import json
from typing import Any, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ASRWord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    word: str
    probability: float | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end_ms < self.start_ms:
            raise ValueError("word end_ms < start_ms")
        return self


class ASRSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: str
    avg_logprob: float | None = None
    compression_ratio: float | None = None
    no_speech_prob: float | None = None
    words: list[ASRWord] | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end_ms < self.start_ms:
            raise ValueError("segment end_ms < start_ms")
        return self


class ASRResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    engine_id: str
    engine_version: str
    model_id: str
    model_revision: str
    device: str
    compute_type: str | None
    params: dict[str, Any]
    language_detected: str | None
    language_probability: float | None
    audio_duration_ms: int = Field(ge=0)
    timing_granularity: Literal["segment", "word", "char"]
    load_s: float
    infer_s: float
    segments: list[ASRSegment]
    # M2 chunked results: absolute ms in the WAV; segments must lie inside window_ms.
    window_ms: tuple[int, int] | None = None
    speech_ms: list[tuple[int, int]] | None = None  # VAD speech regions; None = unknown

    @model_validator(mode="after")
    def _segments_sorted_and_bounded(self) -> Self:
        lo, hi = self.window_ms if self.window_ms is not None else (0, self.audio_duration_ms)
        prev_start = 0
        for i, s in enumerate(self.segments):
            if s.start_ms < prev_start:
                raise ValueError(f"segmento {i} fora de ordem")
            if s.start_ms < lo or s.end_ms > hi:
                raise ValueError(f"segmento {i} fora da janela [{lo}, {hi})")
            prev_start = s.start_ms
        return self


def _clean(segments: list[ASRSegment], lo: int, hi: int) -> tuple[list[ASRSegment], int]:
    fixed = 0
    kept: list[ASRSegment] = []
    for s in segments:
        start, end = max(lo, min(s.start_ms, hi)), max(lo, min(s.end_ms, hi))
        if end <= start:
            if not s.text.strip():
                fixed += 1
                continue  # empty and degenerate: nothing to lose
            # keep the words with the smallest valid span inside the window (spec §5.2:
            # never drop recognised text silently; the count goes to the chunk metrics)
            start, end = (start, start + 1) if start < hi else (hi - 1, hi)
        if (start, end) != (s.start_ms, s.end_ms):
            fixed += 1
            s = s.model_copy(update={"start_ms": start, "end_ms": end, "words": None})
        kept.append(s)
    kept.sort(key=lambda s: (s.start_ms, s.end_ms))
    return kept, fixed


def sanitize_segments(result: ASRResult) -> tuple[ASRResult, int]:
    """Clamp segments to the window, drop empty ones and sort (spec §5.2 "validar ordem e
    bounds"). Returns the cleaned result and how many segments were changed or dropped."""
    lo, hi = result.window_ms if result.window_ms is not None else (0, result.audio_duration_ms)
    kept, fixed = _clean(list(result.segments), lo, hi)
    data = result.model_dump()
    data["segments"] = [s.model_dump() for s in kept]
    return ASRResult.model_validate(data), fixed


def parse_sanitized(text: str) -> tuple[ASRResult, int]:
    """Parse a runtime's result, repairing out-of-window or unordered segments instead of
    rejecting the whole chunk; anything else invalid raises ValidationError/ValueError."""
    data: Any = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("resultado de ASR não é um objeto")
    d = cast(dict[str, Any], data)
    raw_segs: Any = d.get("segments")
    w: Any = d.get("window_ms")
    if not isinstance(raw_segs, list) or not isinstance(w, list | tuple):
        return ASRResult.model_validate(d), 0  # let the contract report what is missing
    segs = [ASRSegment.model_validate(x) for x in cast(list[Any], raw_segs)]
    win = cast(list[int], w)
    kept, fixed = _clean(segs, int(win[0]), int(win[1]))
    return ASRResult.model_validate({**d, "segments": [s.model_dump() for s in kept]}), fixed


class LanguageSample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_ms: tuple[int, int]
    language: str
    probability: float = Field(ge=0.0, le=1.0)


class LanguageDetectResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    samples: list[LanguageSample]
