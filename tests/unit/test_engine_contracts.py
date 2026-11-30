from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from babelith.domain.errors import BabelithError, ErrorCode
from babelith.engines.contracts import ASRRequest, TTSRequest
from babelith.engines.registry import load_registry, require_engine

ENGINES = Path(__file__).resolve().parents[2] / "config" / "engines.yaml"


def test_registry_and_require() -> None:
    reg = load_registry(ENGINES)
    assert reg["fake_asr"].kind == "runtime" and reg["fake_asr"].stage == "asr"
    assert reg["fake_asr"].runtime == "fake" and reg["fake_asr"].entry == "fake_engine.py"
    assert reg["ffmpeg"].kind == "builtin" and reg["ffmpeg"].gpu is False
    assert all(d.local_only for d in reg.values())
    with pytest.raises(BabelithError) as e:
        require_engine(reg, "faster_whisper")
    assert e.value.code is ErrorCode.MODEL_NOT_INSTALLED


def test_registry_rejects_unknown_fields(tmp_path: Path) -> None:
    p = tmp_path / "e.yaml"
    p.write_text(
        "schema_version: 1\nengines:\n  x:\n    engine_id: y\n    surprise: 1\n", encoding="utf-8"
    )
    with pytest.raises((ValidationError, BabelithError)):
        load_registry(p)


def test_contract_forbids_extra() -> None:
    data: dict[str, Any] = {
        "schema_version": 1, "audio_path": "a.wav", "locale": "en", "window_ms": None,
        "params": {}, "output_path": "o.json",
    }  # fmt: skip
    assert ASRRequest.model_validate(data).locale == "en"
    with pytest.raises(ValidationError):
        ASRRequest.model_validate({**data, "surprise": 1})
    with pytest.raises(ValidationError):
        ASRRequest.model_validate({**data, "schema_version": 2})


def test_tts_request_target_optional() -> None:
    r = TTSRequest(
        schema_version=1, text="olá", locale="pt-BR", voice_id="v", target_ms=None, params={},
        output_path="o.wav",
    )  # fmt: skip
    assert r.target_ms is None
