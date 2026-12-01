"""M3 gate report for one job: checks (PASS/FAIL) + metrics, no lesson text.

    uv run python scripts/m3/gate_report.py <job-id> [--second-job ID] [--exports PATHS.json]
                                            [--workspace DIR]

``--exports`` is the JSON printed by ``babelith export <job> --format all --json``.
Writes <workspace>/logs/m3-gate-<job>.json and .md; exit 0 only if every check passes.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from babelith.application.context import open_context
from babelith.bench.m3_gate import collect_snapshot, evaluate_m3_gate, gate_metrics, render_markdown


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("job_id")
    ap.add_argument("--second-job", default=None)
    ap.add_argument("--exports", type=Path, default=None)
    ap.add_argument("--workspace", type=Path, default=None)
    args = ap.parse_args()
    paths: list[Path] = []
    if args.exports is not None:
        data = json.loads(args.exports.read_text("utf-8-sig"))
        paths = [Path(p) for p in data["paths"]]
    ctx = open_context(args.workspace)
    with ctx.session() as s:
        snap = collect_snapshot(s, ctx.ws, args.job_id, args.second_job, paths)
    checks = evaluate_m3_gate(snap)
    metrics = gate_metrics(snap)
    base = ctx.ws.logs_dir / f"m3-gate-{args.job_id}"
    report = {"job_id": args.job_id, "checks": checks, "metrics": metrics}
    base.with_suffix(".json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    md = render_markdown(snap, checks, metrics)
    base.with_suffix(".md").write_text(md, encoding="utf-8")
    print(md)
    print(f"relatório: {base.with_suffix('.md')}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
