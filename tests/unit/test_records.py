import json
import re
from typing import Any

import pytest
from pydantic import ValidationError

from babelith.bench.records import RunRecord, append_record, compute_rtf, new_run_id


def make_record(**overrides: Any) -> RunRecord:
    base: dict[str, Any] = {
        "run_id": "m0-20261129T120000-abcdef",
        "corpus_hash": "c" * 64,
        "sample_id": "en_01",
        "duration_s": 600.0,
        "locale": "en",
        "stage": "asr",
        "engine_id": "faster_whisper",
        "model_revision": "rev1",
        "config_hash": "h" * 64,
        "cold_start_s": 5.0,
        "wall_s": 60.0,
        "rtf": 0.1,
        "peak_vram_mb": 4000,
        "peak_ram_mb": 2000,
        "disk_peak_bytes": 1000,
        "metrics": {"wer": 0.1},
        "errors": [],
        "notes": "",
        "na_reasons": {},
    }
    base.update(overrides)
    return RunRecord.model_validate(base)


def test_rtf_and_invalid_duration():
    assert compute_rtf(90.0, 180.0) == 0.5
    with pytest.raises(ValueError):
        compute_rtf(1.0, 0.0)


def test_missing_metric_requires_reason():
    with pytest.raises(ValidationError):
        make_record(peak_vram_mb=None, na_reasons={})
    rec = make_record(peak_vram_mb=None, na_reasons={"peak_vram_mb": "nvidia-smi ausente"})
    assert rec.peak_vram_mb is None


def test_none_metric_value_requires_reason():
    with pytest.raises(ValidationError):
        make_record(metrics={"wer": None})
    assert make_record(metrics={"wer": None}, na_reasons={"wer": "sem referência"})


def test_extra_fields_forbidden():
    with pytest.raises(ValidationError):
        make_record(surprise=1)


def test_append_record_writes_jsonl_and_csv(tmp_path):
    append_record(make_record(), tmp_path / "r.jsonl", tmp_path / "r.csv")
    append_record(make_record(), tmp_path / "r.jsonl", tmp_path / "r.csv")
    assert len((tmp_path / "r.jsonl").read_text("utf-8").splitlines()) == 2
    lines = (tmp_path / "r.csv").read_text("utf-8").splitlines()
    assert len(lines) == 3  # header + 2
    assert lines[0].startswith("run_id,")


def test_csv_cells_hold_json(tmp_path):
    import csv

    append_record(make_record(errors=["x"]), tmp_path / "r.jsonl", tmp_path / "r.csv")
    with (tmp_path / "r.csv").open(encoding="utf-8", newline="") as f:
        row = next(csv.DictReader(f))
    assert json.loads(row["metrics"]) == {"wer": 0.1}
    assert json.loads(row["errors"]) == ["x"]


def test_new_run_id_format():
    assert re.fullmatch(r"m0-\d{8}T\d{6}-[0-9a-f]{6}", new_run_id())
