from dataclasses import replace

from babelith.bench.m6_gate import CHECKS, M6Snapshot, evaluate_m6_gate, read_peaks, render_markdown

H3 = 3 * 3600 * 1000

GOOD = M6Snapshot(
    course_id="crs_x", total_duration_ms=H3, jobs=4, terminal=4, completed=4, problems=0,
    redone_tasks=0, interrupted_by_stage={"asr": 1, "tts": 2, "fit": 1}, crash_exits=1,
    offline_confirmed=True, stage_wall_s={"asr": 100.0}, peak_vram_mb=7000.0, peak_ram_mb=9000.0,
)  # fmt: skip


def test_all_checks_pass() -> None:
    checks = evaluate_m6_gate(GOOD)
    assert tuple(checks) == CHECKS and all(checks.values())


def test_each_check_can_fail() -> None:
    assert not evaluate_m6_gate(replace(GOOD, total_duration_ms=H3 - 1))["duration_3h"]
    assert not evaluate_m6_gate(replace(GOOD, offline_confirmed=None))["offline"]
    assert not evaluate_m6_gate(replace(GOOD, redone_tasks=1))["no_redone_tasks"]
    assert not evaluate_m6_gate(replace(GOOD, jobs=1, terminal=1))["several_videos"]
    assert not evaluate_m6_gate(replace(GOOD, terminal=3))["all_terminal"]
    assert not evaluate_m6_gate(replace(GOOD, problems=2))["no_problems"]
    assert not evaluate_m6_gate(replace(GOOD, interrupted_by_stage={"tts": 1}))["killed_in_asr"]
    assert not evaluate_m6_gate(replace(GOOD, interrupted_by_stage={"asr": 1}))["killed_in_tts"]
    assert not evaluate_m6_gate(replace(GOOD, crash_exits=0))["crashed_in_commit"]
    assert evaluate_m6_gate(replace(GOOD, total_duration_ms=0), min_duration_ms=0)["duration_3h"]


def test_detect_language_counts_as_asr() -> None:
    snap = replace(GOOD, interrupted_by_stage={"detect_language": 1, "tts": 1})
    assert evaluate_m6_gate(snap)["killed_in_asr"]


def test_read_peaks(tmp_path) -> None:  # noqa: ANN001
    csv = tmp_path / "peaks.csv"
    csv.write_text("ts,vram_mb,ram_mb\n1,100,2000\n2,7100.5,1500\n3,,\n", encoding="utf-8")
    assert read_peaks(csv) == {"vram_mb": 7100.5, "ram_mb": 2000.0}
    assert read_peaks(tmp_path / "missing.csv") == {"vram_mb": None, "ram_mb": None}


def test_markdown_lists_every_check() -> None:
    md = render_markdown(GOOD, evaluate_m6_gate(GOOD))
    for c in CHECKS:
        assert f"`{c}`" in md
    assert "PASS" in md
