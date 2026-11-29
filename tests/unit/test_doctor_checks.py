import subprocess
from pathlib import Path

from babelith.doctor.checks import (
    check_binary,
    check_disk,
    check_nvidia_smi,
    check_python,
    check_sync_folders,
)
from babelith.doctor.models import CheckResult, CheckStatus, DoctorReport


def test_sync_folder_detected():
    env = {"OneDrive": r"C:\Users\ander\OneDrive"}
    r = check_sync_folders({"repo": Path(r"C:\Users\ander\OneDrive\Documents\DEV\BABELITH")}, env)
    assert r.status is CheckStatus.WARN and r.code == "SYNC_FOLDER"
    assert check_sync_folders({"repo": Path(r"C:\dev\babelith")}, env).status is CheckStatus.PASS


def test_sync_folder_detected_by_component_without_env():
    r = check_sync_folders({"models": Path(r"D:\Dropbox\models")}, {})
    assert r.status is CheckStatus.WARN and r.data["paths"] == {"models": r"D:\Dropbox\models"}


def test_missing_ffmpeg_fails_with_code():
    def runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(cmd[0])

    r = check_binary("ffmpeg", runner=runner)
    assert r.status is CheckStatus.FAIL and r.code == "DEPENDENCY_MISSING"


def test_ffmpeg_version_parsed():
    out = "ffmpeg version 8.0-full_build-www.gyan.dev Copyright\nconfiguration: --enable-gpl\n"
    r = check_binary("ffmpeg", runner=lambda c: subprocess.CompletedProcess(c, 0, out, ""))
    assert r.status is CheckStatus.PASS
    assert r.data["version"] == "8.0-full_build-www.gyan.dev"
    assert r.data["configuration"] == "--enable-gpl"


def test_nvidia_smi_parsed():
    out = "NVIDIA GeForce RTX 4070 Laptop GPU, 610.62, 8188, 1174\n"
    r = check_nvidia_smi(runner=lambda c: subprocess.CompletedProcess(c, 0, out, ""))
    assert r.status is CheckStatus.PASS
    assert r.data == {
        "name": "NVIDIA GeForce RTX 4070 Laptop GPU",
        "driver": "610.62",
        "memory_total_mb": 8188,
        "memory_used_mb": 1174,
    }


def test_nvidia_smi_missing_warns():
    def runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(cmd[0])

    r = check_nvidia_smi(runner=runner)
    assert r.status is CheckStatus.WARN and r.code == "GPU_NOT_FOUND"


def test_disk_warns_below_threshold(tmp_path: Path):
    assert check_disk(tmp_path, warn_below_gb=1e9).status is CheckStatus.WARN
    assert check_disk(tmp_path, warn_below_gb=0).status is CheckStatus.PASS


def test_python_check_reports_version():
    r = check_python()
    assert r.data["version"].startswith("3.12")


def test_overall_precedence():
    def c(s: CheckStatus) -> CheckResult:
        return CheckResult(id="x", status=s, code=None, message="", data={})

    assert (
        DoctorReport(checks=[c(CheckStatus.PASS), c(CheckStatus.WARN)]).overall is CheckStatus.WARN
    )
    assert (
        DoctorReport(checks=[c(CheckStatus.WARN), c(CheckStatus.FAIL)]).overall is CheckStatus.FAIL
    )
    assert (
        DoctorReport(checks=[c(CheckStatus.PASS), c(CheckStatus.NOT_RUN)]).overall
        is CheckStatus.PASS
    )
