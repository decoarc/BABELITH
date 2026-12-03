"""Fit, mix and export profile params (ADR 0007 §7), validated when a job is created."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from babelith.asr.errors import validation_summary
from babelith.domain.errors import BabelithError, ErrorCode


class FitParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_tempo: float = Field(1.15, ge=1.0, le=2.0)
    min_tempo: float = Field(0.90, ge=0.5, le=1.0)  # validated, never applied (ADR 0007 §2)
    max_fit_regenerations: int = Field(2, ge=0, le=5)
    rms_target_dbfs: float = Field(-20.0, ge=-40.0, le=-6.0)

    @model_validator(mode="after")
    def _order(self) -> FitParams:
        if not self.min_tempo <= 1.0 <= self.max_tempo:
            raise ValueError("min_tempo ≤ 1.0 ≤ max_tempo")
        return self


class MixParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    loudness_lufs: float = Field(-16.0, ge=-70.0, le=-5.0)
    true_peak_dbtp: float = Field(-1.0, ge=-9.0, le=0.0)
    lra: float = Field(11.0, ge=1.0, le=50.0)
    sample_rate: Literal[48000] = 48000
    channels: Literal[1, 2] = 2


class ExportParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    audio_codec: Literal["flac", "aac"] = "flac"


_SECTIONS: dict[str, type[BaseModel]] = {"fit": FitParams, "mix": MixParams, "export": ExportParams}


def validate_dub_params(params: Mapping[str, Mapping[str, Any]]) -> None:
    """INVALID_INPUT naming the section when ``params.fit``/``mix``/``export`` is out of range."""
    for section, model in _SECTIONS.items():
        try:
            model.model_validate(dict(params.get(section, {})))
        except ValidationError as e:
            raise BabelithError(
                ErrorCode.INVALID_INPUT, f"params.{section} inválido: {validation_summary(e)}"
            ) from e


def fit_params(params: Mapping[str, Mapping[str, Any]]) -> FitParams:
    return FitParams.model_validate(dict(params.get("fit", {})))


def mix_params(params: Mapping[str, Mapping[str, Any]]) -> MixParams:
    return MixParams.model_validate(dict(params.get("mix", {})))


def export_params(params: Mapping[str, Mapping[str, Any]]) -> ExportParams:
    return ExportParams.model_validate(dict(params.get("export", {})))
