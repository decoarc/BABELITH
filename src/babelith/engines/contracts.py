"""Versioned engine contracts (spec §6.3). Audio travels by path, never inline."""

from __future__ import annotations

from typing import Any, Literal, Protocol, Self

from pydantic import BaseModel, ConfigDict, model_validator


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelSpec(_Contract):
    """A loadable model. ``dir`` is relative to ``<workspace>/models``; "" means no weights.

    ``marker`` is the file whose presence proves the weights are provisioned.
    """

    model_id: str
    model_revision: str
    dir: str
    marker: str = "model.bin"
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


def _interval(v: tuple[int, int], name: str) -> tuple[int, int]:
    if v[0] < 0 or v[1] <= v[0]:
        raise ValueError(f"{name} inválido: {v}")
    return v


class ASRChunkRequest(_Contract):
    """Transcribe one chunk (spec §5.2). Times are absolute ms in the 16 kHz WAV; the runtime
    reads only ``read_ms`` and returns segments in absolute time."""

    schema_version: Literal[1]
    kind: Literal["transcribe"]
    audio_path: str
    read_ms: tuple[int, int]
    core_ms: tuple[int, int]
    language: str | None
    params: dict[str, Any]
    output_path: str

    @model_validator(mode="after")
    def _windows(self) -> Self:
        _interval(self.read_ms, "read_ms")
        _interval(self.core_ms, "core_ms")
        if not (self.read_ms[0] <= self.core_ms[0] and self.core_ms[1] <= self.read_ms[1]):
            raise ValueError("core_ms fora de read_ms")
        return self


class LanguageDetectRequest(_Contract):
    schema_version: Literal[1]
    kind: Literal["detect_language"]
    audio_path: str
    samples_ms: list[tuple[int, int]]
    output_path: str


class ASRResponse(_Contract):
    output_path: str
    segments: int
    audio_duration_ms: int


class TranslateUnitIn(_Contract):
    id: str
    text: str
    context_before: list[str] = []
    context_after: list[str] = []


class GlossaryPair(_Contract):
    source: str
    preferred: str


class TranslateBatchRequest(_Contract):
    """Translate one batch of sentence units (spec §5.3, ADR 0005). ``attempt`` 0 is the first
    try; retries send only the units that failed validation, with ``attempt + 1``."""

    schema_version: Literal[1]
    kind: Literal["translate"]
    source_locale: str
    target_locale: str
    units: list[TranslateUnitIn]
    glossary: list[GlossaryPair]
    params: dict[str, Any]
    attempt: int
    output_path: str


class TranslatedUnit(_Contract):
    id: str
    text: str


class TranslateBatchResult(_Contract):
    schema_version: Literal[1]
    engine_id: str
    model_id: str
    model_revision: str
    prompt_template: str
    load_s: float
    infer_s: float
    units: list[TranslatedUnit]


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


class AdaptItemIn(_Contract):
    """One utterance whose translation does not fit its budget (spec §5.5.1)."""

    id: str
    source_text: str
    translated_text: str
    target_syllables: int
    glossary_terms: list[str] = []
    context_before: list[str] = []
    context_after: list[str] = []
    reasons: list[str] = []  # validation failures of the previous attempt


class AdaptBatchRequest(_Contract):
    schema_version: Literal[1]
    kind: Literal["adapt"]
    target_locale: str
    units: list[AdaptItemIn]
    params: dict[str, Any]
    attempt: int
    output_path: str


class AdaptedUnit(_Contract):
    id: str
    dub_text: str


class AdaptBatchResult(_Contract):
    schema_version: Literal[1]
    engine_id: str
    model_id: str
    model_revision: str
    prompt_hash: str
    load_s: float
    infer_s: float
    units: list[AdaptedUnit]
    structure_error: str | None = None
    calls: int = 0


class TTSVoice(_Contract):
    id: str
    reference_wav: str | None
    reference_text: str | None
    reference_sha256: str | None


class TTSItemIn(_Contract):
    id: str
    text: str
    target_ms: int | None = None
    file: str | None = None  # WAV file stem in out_dir (default: id); written temp + rename


class TTSBatchRequest(_Contract):
    schema_version: Literal[1]
    kind: Literal["tts"]
    locale: str
    items: list[TTSItemIn]
    voice: TTSVoice
    seed: int
    attempt: int
    params: dict[str, Any]
    out_dir: str
    output_path: str


class TTSTake(_Contract):
    id: str
    wav_path: str
    sample_rate: int


class TTSBatchResult(_Contract):
    schema_version: Literal[1]
    engine_id: str
    model_id: str
    model_revision: str
    supports_duration_control: bool
    load_s: float
    infer_s: float
    items: list[TTSTake]
    warnings: list[str] = []
    synthesized: int = 0


class ASREngine(Protocol):
    def transcribe(self, request: ASRChunkRequest) -> ASRResponse: ...


class TranslationEngine(Protocol):
    def translate(self, request: TranslationRequest) -> TranslationResult: ...


class AdaptationEngine(Protocol):
    def adapt(self, request: AdaptationRequest) -> AdaptationResult: ...


class TTSEngine(Protocol):
    def synthesize(self, request: TTSRequest) -> TTSResult: ...
