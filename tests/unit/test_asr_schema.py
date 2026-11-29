from typing import Any

import pytest
from pydantic import ValidationError

from babelith.asr.schema import ASRResult

BASE: dict[str, Any] = {
    "schema_version": 1,
    "engine_id": "faster_whisper",
    "engine_version": "1.2.0",
    "model_id": "large-v3",
    "model_revision": "abc",
    "device": "cuda:0",
    "compute_type": "float16",
    "params": {},
    "language_detected": "en",
    "language_probability": 0.99,
    "audio_duration_ms": 10_000,
    "timing_granularity": "segment",
    "load_s": 1.0,
    "infer_s": 2.0,
}


def seg(start: int, end: int, text: str = "x") -> dict[str, Any]:
    return {
        "start_ms": start,
        "end_ms": end,
        "text": text,
        "avg_logprob": None,
        "compression_ratio": None,
        "no_speech_prob": None,
        "words": None,
    }


def test_empty_asr_result_is_valid():
    assert ASRResult.model_validate({**BASE, "segments": []}).segments == []


def test_asr_segment_out_of_bounds_rejected():
    with pytest.raises(ValidationError):
        ASRResult.model_validate({**BASE, "audio_duration_ms": 1000, "segments": [seg(500, 1500)]})


def test_asr_segment_negative_or_inverted_rejected():
    with pytest.raises(ValidationError):
        ASRResult.model_validate({**BASE, "segments": [seg(-1, 100)]})
    with pytest.raises(ValidationError):
        ASRResult.model_validate({**BASE, "segments": [seg(500, 100)]})


def test_asr_segments_must_be_sorted():
    with pytest.raises(ValidationError):
        ASRResult.model_validate({**BASE, "segments": [seg(2000, 3000), seg(0, 1000)]})


def test_asr_extra_field_forbidden():
    with pytest.raises(ValidationError):
        ASRResult.model_validate({**BASE, "segments": [], "surprise": 1})


def test_words_roundtrip():
    s = {**seg(0, 1000, "hi"), "words": [{"start_ms": 0, "end_ms": 400, "word": "hi"}]}
    r = ASRResult.model_validate({**BASE, "timing_granularity": "word", "segments": [s]})
    words = r.segments[0].words
    assert words is not None and words[0].probability is None
