"""M2 gate report for one job: checks (PASS/FAIL) + metrics, no lesson text.

    uv run python scripts/m2/gate_report.py <job-id> [--workspace DIR] [--vram-log CSV]

Writes <workspace>/logs/m2-gate-<job>.json and .md; exit 0 only if every check passes.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from babelith.application.context import open_context
from babelith.bench.m2_gate import collect_snapshot, evaluate_gate, gate_metrics, render_markdown


def _vram_peak(path: Path | None) -> int | None:
    if path is None or not path.is_file():
        return None
    values = []
    for line in path.read_text("utf-8", errors="replace").splitlines():
        first = line.split(",")[0].strip()
        if first.isdigit():
            values.append(int(first))
    return max(values) if values else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("job_id")
    ap.add_argument("--workspace", type=Path, default=None)
    ap.add_argument("--vram-log", type=Path, default=None)
    args = ap.parse_args()
    ctx = open_context(args.workspace)
    with ctx.session() as s:
        snap = collect_snapshot(s, ctx.ws, args.job_id)
    checks = evaluate_gate(snap)
    metrics = gate_metrics(snap, _vram_peak(args.vram_log))
    base = ctx.ws.logs_dir / f"m2-gate-{args.job_id}"
    report = {"job_id": args.job_id, "checks": checks, "metrics": metrics}
    base.with_suffix(".json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    md = render_markdown(args.job_id, checks, metrics)
    base.with_suffix(".md").write_text(md, encoding="utf-8")
    print(md)
    print(f"relatório: {base.with_suffix('.md')}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
