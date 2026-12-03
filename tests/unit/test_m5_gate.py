import copy
from typing import Any

import pytest

from babelith.bench.m5_gate import CHECKS, evaluate_m5_gate, render_markdown


def _snap() -> dict[str, Any]:
    return {
        "job_id": "job_x", "target_locale": "pt-BR",
        "streams": [{"kind": "video", "language": None}, {"kind": "audio", "language": "eng"},
                    {"kind": "audio", "language": "por"}, {"kind": "subtitle", "language": "eng"},
                    {"kind": "subtitle", "language": "por"}],
        "manifest_checks": {"video_copy": True, "duration_ms_delta": 12, "source_unchanged": True},
        "video_hash": {"mkv": "abc", "source": "abc"},
        "duration_delta_ms": 12,
        "overlaps": 0, "overlap_units": [], "accepted_units": [],
        "open_blockers": 0,
        "source_sha256": {"now": "s1", "imported": "s1"},
        "loudness": {"normalized": True, "output_i": -16.2, "output_tp": -1.4,
                     "target_i": -16.0, "target_tp": -1.0},
        "metrics": {"fit_s": 1.0, "mix_s": 2.0, "export_s": 3.0, "refit_rounds": 1,
                    "refit_units": 2, "tempo_p50": 1.0, "tempo_p90": 1.1},
    }  # fmt: skip


def test_all_checks_pass_on_a_good_snapshot() -> None:
    checks = evaluate_m5_gate(_snap())
    assert list(checks) == list(CHECKS) and all(checks.values()), checks


def _set(snap: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    s = copy.deepcopy(snap)
    *head, last = path.split(".")
    d = s
    for k in head:
        d = d[k]
    d[last] = value
    return s


@pytest.mark.parametrize(("path", "value", "check"), [
    ("streams", None, "mkv_streams"),
    ("streams", [{"kind": "video", "language": None}, {"kind": "audio", "language": "eng"},
                 {"kind": "audio", "language": "por"}], "mkv_streams"),
    ("streams", [{"kind": "video", "language": None}, {"kind": "audio", "language": "eng"},
                 {"kind": "audio", "language": None}, {"kind": "subtitle", "language": "eng"},
                 {"kind": "subtitle", "language": "por"}], "mkv_streams"),
    ("video_hash.mkv", "zzz", "video_copy"),
    ("manifest_checks.video_copy", None, "video_copy"),
    ("duration_delta_ms", 101, "duration"),
    ("duration_delta_ms", -101, "duration"),
    ("duration_delta_ms", None, "duration"),
    ("open_blockers", 1, "no_open_blockers"),
    ("source_sha256.now", "s2", "source_unchanged"),
    ("manifest_checks.source_unchanged", False, "source_unchanged"),
    ("loudness.output_i", -17.2, "loudness"),
    ("loudness.output_i", -14.9, "loudness"),
    ("loudness.output_tp", -0.6, "loudness"),
    ("loudness.output_i", None, "loudness"),
])  # fmt: skip
def test_each_check_fails_alone(path: str, value: Any, check: str) -> None:
    checks = evaluate_m5_gate(_set(_snap(), path, value))
    assert [k for k, v in checks.items() if not v] == [check]


def test_overlaps_need_an_accepted_issue_per_unit() -> None:
    s = _set(_set(_snap(), "overlaps", 1), "overlap_units", ["sen_00003"])
    assert evaluate_m5_gate(s)["no_unapproved_overlap"] is False
    s = _set(s, "accepted_units", ["fit:sen_00003"])
    assert evaluate_m5_gate(s)["no_unapproved_overlap"] is True


def test_silent_track_passes_loudness() -> None:
    s = _set(_snap(), "loudness", {"normalized": False, "output_i": float("-inf"),
                                   "output_tp": float("-inf"), "target_i": -16.0,
                                   "target_tp": -1.0})  # fmt: skip
    assert evaluate_m5_gate(s)["loudness"] is True


def test_markdown_lists_every_check_and_metrics() -> None:
    s = _set(_snap(), "open_blockers", 2)
    md = render_markdown(s)
    for name in CHECKS:
        assert f"| {name} |" in md
    assert "| no_open_blockers | FAIL |" in md and "| duration | PASS |" in md
    assert "tempo_p90" in md and "job_x" in md
