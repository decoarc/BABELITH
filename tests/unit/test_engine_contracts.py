from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from babelith.domain.errors import BabelithError, ErrorCode
from babelith.engines.contracts import ASRChunkRequest, LanguageDetectRequest, TTSRequest
from babelith.engines.registry import load_registry, require_engine

ENGINES = Path(__file__).resolve().parents[2] / "config" / "engines.yaml"


def test_registry_and_require() -> None:
    reg = load_registry(ENGINES)
    assert reg["fake_asr"].kind == "runtime" and reg["fake_asr"].stage == "asr"
    assert reg["fake_asr"].runtime == "fake" and reg["fake_asr"].entry == "fake_engine.py"
    assert reg["ffmpeg"].kind == "builtin" and reg["ffmpeg"].gpu is False
    assert all(d.local_only for d in reg.values())
    with pytest.raises(BabelithError) as e:
        require_engine(reg, "qwen3_asr")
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
        "schema_version": 1, "kind": "transcribe", "audio_path": "a.wav",
        "read_ms": (0, 302_000), "core_ms": (0, 300_000), "language": "en",
        "params": {}, "output_path": "o.json",
    }  # fmt: skip
    assert ASRChunkRequest.model_validate(data).language == "en"
    with pytest.raises(ValidationError):
        ASRChunkRequest.model_validate({**data, "surprise": 1})
    with pytest.raises(ValidationError):
        ASRChunkRequest.model_validate({**data, "schema_version": 2})
    with pytest.raises(ValidationError):
        ASRChunkRequest.model_validate({**data, "read_ms": (5, 1)})
    with pytest.raises(ValidationError):  # core must lie inside read
        ASRChunkRequest.model_validate({**data, "core_ms": (0, 303_000)})


def test_language_detect_request() -> None:
    r = LanguageDetectRequest(
        schema_version=1, kind="detect_language", audio_path="a.wav",
        samples_ms=[(0, 30_000)], output_path="o.json",
    )  # fmt: skip
    assert r.samples_ms == [(0, 30_000)]


def test_tts_request_target_optional() -> None:
    r = TTSRequest(
        schema_version=1, text="olá", locale="pt-BR", voice_id="v", target_ms=None, params={},
        output_path="o.wav",
    )  # fmt: skip
    assert r.target_ms is None


def test_dub_batch_contracts_roundtrip() -> None:
    from babelith.engines.contracts import (
        AdaptBatchRequest,
        AdaptBatchResult,
        TTSBatchRequest,
        TTSBatchResult,
    )

    req = AdaptBatchRequest.model_validate({
        "schema_version": 1, "kind": "adapt", "target_locale": "pt-BR", "attempt": 0,
        "params": {}, "output_path": "o.json",
        "units": [{"id": "u1", "source_text": "s", "translated_text": "t", "target_syllables": 9}],
    })  # fmt: skip
    assert req.units[0].reasons == [] and req.units[0].glossary_terms == []
    res = AdaptBatchResult.model_validate({
        "schema_version": 1, "engine_id": "e", "model_id": "m", "model_revision": "r",
        "prompt_hash": "h", "load_s": 0, "infer_s": 0, "units": [{"id": "u1", "dub_text": "d"}],
    })  # fmt: skip
    assert res.structure_error is None and res.calls == 0
    tts = TTSBatchRequest.model_validate({
        "schema_version": 1, "kind": "tts", "locale": "pt-BR", "seed": 1, "attempt": 0,
        "params": {}, "out_dir": "d", "output_path": "o.json",
        "voice": {"id": "none", "reference_wav": None, "reference_text": None,
                  "reference_sha256": None},
        "items": [{"id": "u1", "text": "olá"}],
    })  # fmt: skip
    assert tts.items[0].target_ms is None
    out = TTSBatchResult.model_validate({
        "schema_version": 1, "engine_id": "e", "model_id": "m", "model_revision": "r",
        "supports_duration_control": True, "load_s": 0, "infer_s": 0,
        "items": [{"id": "u1", "wav_path": "u1.wav", "sample_rate": 24000}],
    })  # fmt: skip
    assert out.synthesized == 0 and out.warnings == []
