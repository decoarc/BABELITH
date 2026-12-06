from pathlib import Path
from typing import Any

import pytest

from babelith.config.dub_params import export_params, validate_dub_params
from babelith.config.settings import load_profile
from babelith.domain.errors import BabelithError, ErrorCode

PROFILES = Path(__file__).resolve().parents[2] / "config" / "profiles"


def _params(**over: dict[str, Any]) -> dict[str, dict[str, Any]]:
    base: dict[str, dict[str, Any]] = {
        "fit": {"max_tempo": 1.15, "min_tempo": 0.90, "max_fit_regenerations": 2,
                "rms_target_dbfs": -20.0},
        "mix": {"loudness_lufs": -16, "true_peak_dbtp": -1, "lra": 11, "sample_rate": 48000,
                "channels": 2},
        "export": {"audio_codec": "flac"},
    }  # fmt: skip
    for k, v in over.items():
        base[k] = {**base[k], **v}
    return base


def _invalid(params: dict[str, dict[str, Any]]) -> None:
    with pytest.raises(BabelithError) as e:
        validate_dub_params(params)
    assert e.value.code is ErrorCode.INVALID_INPUT


def test_defaults_validate() -> None:
    validate_dub_params(_params())
    assert export_params({}).audio_codec == "aac"


def test_max_tempo_out_of_range() -> None:
    _invalid(_params(fit={"max_tempo": 2.5}))


def test_min_tempo_above_one() -> None:
    _invalid(_params(fit={"min_tempo": 1.05}))


def test_unknown_codec() -> None:
    _invalid(_params(export={"audio_codec": "mp3"}))


def test_unknown_key() -> None:
    _invalid(_params(mix={"bogus": 1}))


@pytest.mark.parametrize("name", ["balanced", "fast", "fake"])
def test_shipped_profiles_validate(name: str) -> None:
    profile = load_profile(name, PROFILES)
    for section in ("fit", "mix", "export"):
        assert section in profile.params
    validate_dub_params(profile.params)
    assert profile.params["export"]["audio_codec"] == "aac"
