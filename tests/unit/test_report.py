from typing import Any

from babelith.bench.records import RunRecord
from babelith.bench.report import summarize_records


def make_record(**overrides: Any) -> RunRecord:
    base: dict[str, Any] = {
        "run_id": "m0-20261129T120000-abcdef",
        "corpus_hash": "c" * 64,
        "sample_id": "en_01",
        "duration_s": 600.0,
        "locale": "en",
        "stage": "asr",
        "engine_id": "faster_whisper:large-v3",
        "model_revision": "rev1",
        "config_hash": "h" * 64,
        "cold_start_s": 5.0,
        "wall_s": 60.0,
        "rtf": 0.1,
        "peak_vram_mb": 4000,
        "peak_ram_mb": 2000,
        "disk_peak_bytes": 1000,
        "metrics": {"wer": 0.123},
        "na_reasons": {},
    }
    base.update(overrides)
    return RunRecord.model_validate(base)


def test_summary_shows_na_with_reason():
    md = summarize_records(
        [make_record(stage="asr", peak_vram_mb=None, na_reasons={"peak_vram_mb": "sem GPU"})]
    )
    assert "## asr" in md and "NA (sem GPU)" in md


def test_summary_groups_by_stage_and_lists_metrics():
    md = summarize_records([make_record(), make_record(stage="tts", metrics={"rate_mean": 5.4})])
    assert md.index("## asr") < md.index("## tts")
    assert "wer=0.123" in md and "rate_mean=5.4" in md and "| 0.100 |" in md


def test_summary_empty():
    assert summarize_records([]) == "_Nenhum registro._\n"
