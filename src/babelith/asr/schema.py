"""ASR result contract shared by every ASR runtime (validated by the core)."""

from typing import Any, Literal, Self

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

    @model_validator(mode="after")
    def _segments_sorted_and_bounded(self) -> Self:
        prev_start = 0
        for i, s in enumerate(self.segments):
            if s.start_ms < prev_start:
                raise ValueError(f"segmento {i} fora de ordem")
            if s.end_ms > self.audio_duration_ms:
                raise ValueError(f"segmento {i} termina após audio_duration_ms")
            prev_start = s.start_ms
        return self
