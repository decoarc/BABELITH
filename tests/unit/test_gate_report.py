import copy
from typing import Any

from babelith.bench.m2_gate import evaluate_gate

SRT = "1\n00:00:01,000 --> 00:00:03,000\nolá\n\n2\n00:00:05,000 --> 00:00:06,000\nmundo\n\n"


def good() -> dict[str, Any]:
    return {
        "duration_ms": 600_000,
        "timeline_offset_ms": 1_000,
        "locale": "zh-CN",
        "chunks": [
            {"ordinal": 0, "core": [0, 300_000], "read": [0, 300_000], "boundary": "silence"},
            {
                "ordinal": 1,
                "core": [300_000, 600_000],
                "read": [300_000, 600_000],
                "boundary": "end",
            },
        ],  # fmt: skip
        "attempts": [
            {
                "unit_key": "chunk:0000",
                "status": "succeeded",
                "worker_session_id": "w1",
                "started_at": "2026-12-01T10:00:00Z",
            },
            {
                "unit_key": "chunk:0001",
                "status": "interrupted",
                "worker_session_id": "w1",
                "started_at": "2026-12-01T10:01:00Z",
            },
            {
                "unit_key": "chunk:0001",
                "status": "interrupted",
                "worker_session_id": "w2",
                "started_at": "2026-12-01T10:02:00Z",
            },
            {
                "unit_key": "chunk:0001",
                "status": "succeeded",
                "worker_session_id": "w3",
                "started_at": "2026-12-01T10:03:00Z",
            },
        ],  # fmt: skip
        "asr_loads": [{"worker_session_id": w} for w in ("w1", "w2", "w3")],
        "segments": [
            {"start_ms": 0, "end_ms": 2_000, "text": "你好", "flags": [], "excluded": False},
            {
                "start_ms": 4_000,
                "end_ms": 5_000,
                "text": "嗯嗯嗯嗯嗯嗯",
                "flags": ["REPEAT"],
                "excluded": False,
            },
            {
                "start_ms": 9_000,
                "end_ms": 9_500,
                "text": "字幕提供",
                "flags": ["PHANTOM", "TEXT_IN_SILENCE"],
                "excluded": True,
            },
        ],  # fmt: skip
        "issues": [
            {"code": "ASR_SUSPECT_HALLUCINATION", "start_ms": 4_000},
            {"code": "ASR_SUSPECT_HALLUCINATION", "start_ms": 9_000},
        ],  # fmt: skip
        "srt": SRT,
    }


def test_all_good_passes() -> None:
    checks = evaluate_gate(good())
    assert all(checks.values()), checks


def test_repeated_chunk_fails_gate() -> None:
    snap = good()
    att = {"unit_key": "chunk:0000", "status": "succeeded", "worker_session_id": "w3"}
    snap["attempts"].append({**att, "started_at": "2026-12-01T10:04:00Z"})
    assert evaluate_gate(snap)["no_chunk_repeated"] is False


def test_rerun_after_success_fails_even_if_interrupted() -> None:
    snap = good()
    att = {"unit_key": "chunk:0000", "status": "interrupted", "worker_session_id": "w2"}
    snap["attempts"].append({**att, "started_at": "2026-12-01T10:05:00Z"})
    assert evaluate_gate(snap)["no_chunk_repeated"] is False


def test_single_kill_fails_kills_check() -> None:
    snap = good()
    snap["attempts"] = [a for a in snap["attempts"] if a["worker_session_id"] != "w2"]
    assert evaluate_gate(snap)["kills_observed_ge_2"] is False


def test_two_loads_in_one_session_fails() -> None:
    snap = good()
    snap["asr_loads"].append({"worker_session_id": "w3"})
    assert evaluate_gate(snap)["asr_load_once_per_worker_session"] is False


def test_gap_in_coverage_fails() -> None:
    snap = good()
    snap["chunks"][1]["core"] = [301_000, 600_000]
    assert evaluate_gate(snap)["coverage"] is False


def test_unflagged_loop_fails() -> None:
    snap = good()
    snap["segments"][1]["flags"] = []  # the detector re-run finds the loop: no issue → FAIL
    snap["issues"] = [i for i in snap["issues"] if i["start_ms"] != 4_000]
    assert evaluate_gate(snap)["zero_unflagged_loops"] is False


def test_text_in_silence_without_issue_fails() -> None:
    snap = good()
    snap["issues"] = [i for i in snap["issues"] if i["start_ms"] != 9_000]
    assert evaluate_gate(snap)["no_text_in_silence_without_issue"] is False


def test_srt_before_offset_or_unordered_fails() -> None:
    snap = good()
    snap["srt"] = "1\n00:00:00,500 --> 00:00:03,000\nx\n\n"
    assert evaluate_gate(snap)["srt_valid"] is False
    snap2 = copy.deepcopy(good())
    snap2["srt"] = SRT.replace("00:00:05,000 --> 00:00:06,000", "00:00:00,900 --> 00:00:06,000")
    assert evaluate_gate(snap2)["srt_valid"] is False
