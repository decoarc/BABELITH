from typing import Any

import pytest
from pydantic import ValidationError

from babelith.asr.schema import ASRResult, ASRSegment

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


def test_segment_outside_window_rejected_by_schema():
    with pytest.raises(ValidationError):
        ASRResult.model_validate({**BASE, "window_ms": (2000, 6000), "segments": [seg(5500, 6700)]})
    with pytest.raises(ValidationError):
        ASRResult.model_validate({**BASE, "window_ms": (2000, 6000), "segments": [seg(1000, 2500)]})


def test_windowed_result_uses_absolute_times():
    r = ASRResult.model_validate(
        {
            **BASE,
            "window_ms": (2000, 6000),
            "speech_ms": [(2000, 5000)],
            "segments": [seg(2100, 4000)],
        }  # fmt: skip
    )
    assert r.window_ms == (2000, 6000) and r.speech_ms == [(2000, 5000)]


def test_sanitize_clamps_and_counts():
    from babelith.asr.schema import sanitize_segments

    raw = ASRResult.model_construct(
        **{**BASE, "window_ms": (2000, 6000), "speech_ms": None},
        segments=[
            ASRSegment(**seg(5500, 6700)),
            ASRSegment(**seg(1000, 2500)),
            ASRSegment(**seg(3000, 3000)),
            ASRSegment(**seg(2500, 2900)),
        ],  # fmt: skip
    )
    clean, fixed = sanitize_segments(raw)
    assert fixed == 3  # two clamped, one zero-length widened to 1 ms (text never dropped)
    assert [(s.start_ms, s.end_ms) for s in clean.segments] == [
        (2000, 2500), (2500, 2900), (3000, 3001), (5500, 6000)
    ]  # fmt: skip
    ASRResult.model_validate(clean.model_dump())  # now passes the strict contract


def test_sanitize_keeps_text_outside_window_at_the_edge():
    from babelith.asr.schema import sanitize_segments

    raw = ASRResult.model_construct(
        **{**BASE, "window_ms": (2000, 6000), "speech_ms": None},
        segments=[ASRSegment(**seg(7000, 8000))],
    )
    clean, fixed = sanitize_segments(raw)
    assert [(s.start_ms, s.end_ms, s.text) for s in clean.segments] == [(5999, 6000, "x")]
    assert fixed == 1


def test_sanitize_drops_only_empty_degenerate_segments():
    from babelith.asr.schema import sanitize_segments

    raw = ASRResult.model_construct(
        **{**BASE, "window_ms": (2000, 6000), "speech_ms": None},
        segments=[ASRSegment(**seg(3000, 3000, "  ")), ASRSegment(**seg(4000, 4000, "então"))],
    )
    clean, fixed = sanitize_segments(raw)
    assert [(s.start_ms, s.end_ms, s.text) for s in clean.segments] == [(4000, 4001, "então")]
    assert fixed == 2


def test_empty_windowed_result_valid():
    r = ASRResult.model_validate(
        {**BASE, "window_ms": (0, 300_000), "speech_ms": [], "segments": []}
    )
    assert r.segments == [] and r.speech_ms == []


def test_language_detect_result():
    from babelith.asr.schema import LanguageDetectResult

    r = LanguageDetectResult.model_validate(
        {
            "schema_version": 1,
            "samples": [{"window_ms": (0, 30000), "language": "zh", "probability": 0.9}],
        }  # fmt: skip
    )
    assert r.samples[0].language == "zh"
    with pytest.raises(ValidationError):
        LanguageDetectResult.model_validate(
            {
                "schema_version": 1,
                "samples": [{"window_ms": (0, 1), "language": "zh", "probability": 1.5}],
            }  # fmt: skip
        )
