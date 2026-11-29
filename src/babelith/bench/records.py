"""Benchmark run records (JSONL + CSV)."""

import csv
import json
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

_OPTIONAL_NUMERIC = (
    "cold_start_s",
    "wall_s",
    "rtf",
    "peak_vram_mb",
    "peak_ram_mb",
    "disk_peak_bytes",
)


def _now() -> datetime:
    return datetime.now(UTC)


class RunRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    corpus_hash: str
    sample_id: str
    duration_s: float
    locale: str
    stage: str
    engine_id: str
    model_revision: str
    config_hash: str
    cold_start_s: float | None
    wall_s: float | None
    rtf: float | None
    peak_vram_mb: int | None
    peak_ram_mb: int | None
    disk_peak_bytes: int | None
    metrics: dict[str, float | int | str | None] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    notes: str = ""
    na_reasons: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_now)

    @model_validator(mode="after")
    def _none_requires_reason(self) -> Self:
        missing = [n for n in _OPTIONAL_NUMERIC if getattr(self, n) is None]
        missing += [k for k, v in self.metrics.items() if v is None]
        unexplained = [n for n in missing if not self.na_reasons.get(n)]
        if unexplained:
            raise ValueError(f"valores None sem motivo em na_reasons: {unexplained}")
        return self


def new_run_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    return f"m0-{stamp}-{secrets.token_hex(3)}"


def compute_rtf(wall_s: float, duration_s: float) -> float:
    if duration_s <= 0:
        raise ValueError(f"duração original deve ser > 0, recebido {duration_s}")
    return wall_s / duration_s


_JSON_CELLS = ("metrics", "na_reasons", "errors")


def append_record(record: RunRecord, jsonl_path: Path, csv_path: Path) -> None:
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with jsonl_path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(record.model_dump_json() + "\n")

    data = record.model_dump(mode="json")
    row = {
        k: json.dumps(v, ensure_ascii=False, sort_keys=True) if k in _JSON_CELLS else v
        for k, v in data.items()
    }
    fields = list(RunRecord.model_fields)
    write_header = not csv_path.exists() or csv_path.stat().st_size == 0
    with csv_path.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        if write_header:
            w.writeheader()
        w.writerow(row)
