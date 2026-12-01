"""Versioned engine contracts (spec §6.3). Audio travels by path, never inline."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelSpec(_Contract):
    """A loadable model. ``dir`` is relative to ``<workspace>/models``; "" means no weights."""

    model_id: str
    model_revision: str
    dir: str
    license_status: Literal["ok", "non_commercial", "unknown"] = "unknown"


class EngineDescriptor(_Contract):
    engine_id: str
    engine_version: str = "0"
    model_id: str | None = None
    model_revision: str | None = None
    device: Literal["cpu", "cuda"] = "cpu"
    dtype: str | None = None
    quantization: str | None = None
    languages: list[str] = []
    capabilities: list[str] = []
    max_input: dict[str, int] = {}
    local_only: Literal[True] = True
    license_status: Literal["ok", "non_commercial", "unknown"] = "unknown"
    status: Literal["candidate", "validated", "blocked", "deprecated"] = "candidate"
    kind: Literal["builtin", "runtime"]
    stage: str
    gpu: bool = False
    runtime: str | None = None
    entry: str | None = None
    launcher: Literal["core", "uv"] = "uv"
    models: dict[str, ModelSpec] = {}


class ASRRequest(_Contract):
    schema_version: Literal[1]
    audio_path: str
    locale: str
    window_ms: tuple[int, int] | None
    params: dict[str, Any]
    output_path: str


class ASRResponse(_Contract):
    output_path: str
    segments: int
    audio_duration_ms: int


class TranslationUnitIn(_Contract):
    id: str
    text: str


class TranslationRequest(_Contract):
    schema_version: Literal[1]
    units: list[TranslationUnitIn]
    context: list[str]
    source_locale: str
    target_locale: str
    glossary: dict[str, str]
    params: dict[str, Any]


class TranslationResult(_Contract):
    schema_version: Literal[1]
    translations: dict[str, str]


class AdaptationRequest(_Contract):
    schema_version: Literal[1]
    unit_id: str
    source_text: str
    translated_text: str
    locale: str
    budget_ms: int
    speech_rate_sps: float
    glossary: dict[str, str]
    params: dict[str, Any]


class AdaptationResult(_Contract):
    schema_version: Literal[1]
    unit_id: str
    dub_text: str
    status: Literal["passthrough", "adapted", "failed_validation"]


class TTSRequest(_Contract):
    schema_version: Literal[1]
    text: str
    locale: str
    voice_id: str
    target_ms: int | None
    params: dict[str, Any]
    output_path: str


class TTSResult(_Contract):
    schema_version: Literal[1]
    output_path: str
    duration_ms: int


class ASREngine(Protocol):
    def transcribe(self, request: ASRRequest) -> ASRResponse: ...


class TranslationEngine(Protocol):
    def translate(self, request: TranslationRequest) -> TranslationResult: ...


class AdaptationEngine(Protocol):
    def adapt(self, request: AdaptationRequest) -> AdaptationResult: ...


class TTSEngine(Protocol):
    def synthesize(self, request: TTSRequest) -> TTSResult: ...
