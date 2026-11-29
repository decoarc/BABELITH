import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from babelith import cli
from babelith.doctor.models import CheckResult, CheckStatus, DoctorReport


def _report(status: CheckStatus) -> DoctorReport:
    return DoctorReport(
        checks=[CheckResult(id="ffmpeg", status=status, code=None, message="m", data={})]
    )


def test_doctor_json_exit_code_3_on_fail(monkeypatch: pytest.MonkeyPatch):
    def fake(workspace: Path, repo_root: Path, include_runtimes: bool) -> DoctorReport:
        return _report(CheckStatus.FAIL)

    monkeypatch.setattr(cli, "run_doctor", fake)
    result = CliRunner().invoke(cli.app, ["doctor", "--json"])
    assert result.exit_code == 3
    assert json.loads(result.stdout)["checks"][0]["status"] == "FAIL"


def test_doctor_text_exit_0_on_warn(monkeypatch: pytest.MonkeyPatch):
    def fake(workspace: Path, repo_root: Path, include_runtimes: bool) -> DoctorReport:
        return _report(CheckStatus.WARN)

    monkeypatch.setattr(cli, "run_doctor", fake)
    result = CliRunner().invoke(cli.app, ["doctor"])
    assert result.exit_code == 0
    assert "ffmpeg" in result.stdout and "WARN" in result.stdout
