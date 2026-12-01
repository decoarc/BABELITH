from typing import Any

from babelith.asr.chunking import plan_chunks
from babelith.asr.schema import ASRResult
from babelith.asr.transcript import build_transcript, issues_from_transcript, srt_from_transcript

BASE: dict[str, Any] = {
    "schema_version": 1, "engine_id": "fake_asr", "engine_version": "1", "model_id": "fake",
    "model_revision": "0", "device": "cpu", "compute_type": None, "params": {},
    "language_detected": "en", "language_probability": 1.0, "audio_duration_ms": 100_000,
    "timing_granularity": "segment", "load_s": 0.0, "infer_s": 0.0,
}  # fmt: skip
PHANTOMS = {"en": ["thanks for watching"]}


def _one_chunk(segs: list[tuple[int, int, str]], speech: list[tuple[int, int]]) -> Any:
    plan = plan_chunks(100_000, [])
    r = ASRResult.model_validate({
        **BASE, "window_ms": (0, 100_000), "speech_ms": speech,
        "segments": [{"start_ms": a, "end_ms": b, "text": t} for a, b, t in segs],
    })  # fmt: skip
    return build_transcript(
        plan, [r], media_id="med_x", job_id="job_x", locale="en", timeline_offset_ms=1_000,
        phantoms=PHANTOMS, language=None,
    )  # fmt: skip


def test_text_in_silence_is_excluded_and_raises_issue() -> None:
    doc = _one_chunk([(1_000, 3_000, "hello"), (50_000, 52_000, "made up")], [(0, 10_000)])
    s0, s1 = doc.segments
    assert not s0.excluded and s1.excluded and "TEXT_IN_SILENCE" in s1.flags
    (iss,) = issues_from_transcript(doc)
    assert iss.code == "ASR_SUSPECT_HALLUCINATION" and iss.start_ms == 50_000
    assert iss.severity == "warning" and iss.excerpt == "made up"


def test_repeat_loop_flagged_kept_with_issue() -> None:
    doc = _one_chunk([(1_000, 3_000, "a b a b a b a b")], [(0, 10_000)])
    (s,) = doc.segments
    assert not s.excluded and "REPEAT" in s.flags
    assert [i.code for i in issues_from_transcript(doc)] == ["ASR_SUSPECT_HALLUCINATION"]


def test_low_confidence_is_flag_only() -> None:
    plan = plan_chunks(100_000, [])
    r = ASRResult.model_validate({
        **BASE, "window_ms": (0, 100_000), "speech_ms": [(0, 100_000)],
        "segments": [{"start_ms": 0, "end_ms": 2_000, "text": "uh", "avg_logprob": -1.5,
                      "no_speech_prob": 0.9}],
    })  # fmt: skip
    doc = build_transcript(plan, [r], media_id="m", job_id="j", locale="en",
                           timeline_offset_ms=0, phantoms={}, language=None)  # fmt: skip
    assert "LOW_CONFIDENCE_NO_SPEECH" in doc.segments[0].flags
    assert issues_from_transcript(doc) == []


def test_srt_shifted_by_offset_and_skips_excluded() -> None:
    doc = _one_chunk([(1_000, 3_000, "hello"), (50_000, 52_000, "made up")], [(0, 10_000)])
    srt = srt_from_transcript(doc)
    assert srt.startswith("1\n00:00:02,000 --> 00:00:04,000\nhello\n")
    assert "made up" not in srt


def test_unknown_speech_never_flags_silence() -> None:
    plan = plan_chunks(100_000, [])
    r = ASRResult.model_validate({
        **BASE, "window_ms": (0, 100_000), "speech_ms": None,
        "segments": [{"start_ms": 50_000, "end_ms": 52_000, "text": "real"}],
    })  # fmt: skip
    doc = build_transcript(plan, [r], media_id="m", job_id="j", locale="en",
                           timeline_offset_ms=0, phantoms={}, language=None)  # fmt: skip
    assert not doc.segments[0].excluded


def test_uncertain_language_issue() -> None:
    plan = plan_chunks(100_000, [])
    r = ASRResult.model_validate({**BASE, "window_ms": (0, 100_000), "speech_ms": [],
                                  "segments": []})  # fmt: skip
    doc = build_transcript(plan, [r], media_id="m", job_id="j", locale="zh",
                           timeline_offset_ms=0, phantoms={},
                           language=("zh", 0.55, True))  # fmt: skip
    (iss,) = issues_from_transcript(doc)
    assert iss.code == "LANGUAGE_UNCERTAIN" and iss.start_ms is None


def test_zh_normalized_but_raw_preserved() -> None:
    plan = plan_chunks(100_000, [])
    seg = {"start_ms": 0, "end_ms": 2_000, "text": "這個"}
    r = ASRResult.model_validate(
        {**BASE, "window_ms": (0, 100_000), "speech_ms": [(0, 100_000)], "segments": [seg]}
    )
    doc = build_transcript(plan, [r], media_id="m", job_id="j", locale="zh-CN",
                           timeline_offset_ms=0, phantoms={}, language=None)  # fmt: skip
    assert doc.segments[0].text_raw == "這個" and doc.segments[0].text_normalized == "这个"
