"""M5 gate report for one exported dubbing job: checks (PASS/FAIL) + metrics, no lesson text.

    uv run python scripts/m5/gate_report.py <job-id> --exports PATHS.json
                                            [--export-seconds S] [--workspace DIR]

``--exports`` is the JSON printed by ``babelith export <job> --json`` (its MKV and manifest are
checked). Writes <workspace>/logs/m5-gate-<job>.json and .md; exit 0 only if every check
passes.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from babelith.application.context import open_context
from babelith.bench.m5_gate import collect, evaluate_m5_gate, render_markdown


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # pyright: ignore[reportAttributeAccessIssue]
    ap = argparse.ArgumentParser()
    ap.add_argument("job_id")
    ap.add_argument("--exports", type=Path, required=True)
    ap.add_argument("--export-seconds", type=float, default=None)
    ap.add_argument("--workspace", type=Path, default=None)
    args = ap.parse_args()
    data = json.loads(args.exports.read_text("utf-8-sig"))
    paths = [Path(p) for p in data["paths"]]
    ctx = open_context(args.workspace)
    with ctx.session() as s:
        snap = collect(s, ctx.ws, args.job_id, paths, args.export_seconds)
    checks = evaluate_m5_gate(snap)
    base = ctx.ws.logs_dir / f"m5-gate-{args.job_id}"
    report = {"job_id": args.job_id, "checks": checks, "snapshot": snap}
    base.with_suffix(".json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    md = render_markdown(snap)
    base.with_suffix(".md").write_text(md, encoding="utf-8")
    print(md)
    print(f"relatório: {base.with_suffix('.md')}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
