"""Write docs/benchmarks/M0-records.md: every M0 RunRecord, one table per stage.

uv run python scripts/m0/report.py
"""

from __future__ import annotations

import json
from pathlib import Path

from babelith.bench.records import RunRecord
from babelith.bench.report import summarize_records

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "docs" / "benchmarks" / "m0_runs.jsonl"
DST = REPO / "docs" / "benchmarks" / "M0-records.md"


def main() -> None:
    lines = SRC.read_text("utf-8").splitlines()
    records = [RunRecord.model_validate(json.loads(line)) for line in lines if line.strip()]
    header = (
        "# M0 — Registros de benchmark\n\n"
        f"Gerado por `scripts/m0/report.py` a partir de `m0_runs.jsonl` ({len(records)} "
        "registros). Não editar à mão.\n\n"
    )
    DST.write_text(header + summarize_records(records), encoding="utf-8", newline="\n")
    print(f"{DST} ({len(records)} registros)")


if __name__ == "__main__":
    main()
