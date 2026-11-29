"""Doctor orchestration and text rendering."""

import os
from pathlib import Path

from babelith.doctor.checks import (
    check_binary,
    check_disk,
    check_nvidia_smi,
    check_python,
    check_sync_folders,
)
from babelith.doctor.models import CheckResult, DoctorReport


def run_doctor(workspace: Path, repo_root: Path, include_runtimes: bool) -> DoctorReport:
    checks: list[CheckResult] = [
        check_python(),
        check_binary("ffmpeg"),
        check_binary("ffprobe"),
        check_nvidia_smi(),
        check_disk(workspace),
        check_sync_folders(
            {"repo": repo_root, "workspace": workspace, "models": workspace / "models"},
            dict(os.environ),
        ),
    ]
    del include_runtimes  # runtime probes are wired in by Task 4
    return DoctorReport(checks=checks)


def render_text(report: DoctorReport) -> str:
    width = max([len(c.id) for c in report.checks] + [len("checagem")])
    lines = ["checagem".ljust(width) + "  status   detalhe"]
    for c in report.checks:
        code = f" [{c.code}]" if c.code else ""
        lines.append(f"{c.id.ljust(width)}  {c.status.value.ljust(7)}  {c.message}{code}")
    lines.append("")
    lines.append(f"resultado geral: {report.overall.value}")
    return "\n".join(lines)
