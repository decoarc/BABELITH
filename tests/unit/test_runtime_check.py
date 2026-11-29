import sys
from pathlib import Path

import pytest

from babelith.doctor import runtime_check
from babelith.doctor.models import CheckStatus
from babelith.doctor.runtime_check import check_runtime


def test_unprovisioned_runtime_is_not_run(tmp_path: Path):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "probe.py").write_text("")
    assert check_runtime("x", tmp_path, tmp_path).status is CheckStatus.NOT_RUN


def _provision(root: Path, probe_body: str) -> None:
    d = root / "x"
    (d / ".venv").mkdir(parents=True)
    (d / "uv.lock").write_text("")
    (d / "probe.py").write_text(probe_body, encoding="utf-8")


PROBE = """
import json, sys
out = sys.argv[sys.argv.index("--out") + 1]
json.dump({{"kernel_ok": {ok}, "device": "cuda:0", "library_versions": {{}},
           "cuda_runtime": "12.8", "cudnn": None, "elapsed_s": 0.1, "error": {err}}},
          open(out, "w", encoding="utf-8"))
"""


@pytest.fixture
def py_launcher(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime_check, "_launcher", lambda root, name: [sys.executable])


@pytest.mark.usefixtures("py_launcher")
def test_kernel_ok_passes(tmp_path: Path):
    _provision(tmp_path / "rt", PROBE.format(ok="True", err="None"))
    r = check_runtime("x", tmp_path / "rt", tmp_path / "ws")
    assert r.status is CheckStatus.PASS and r.data["device"] == "cuda:0"


@pytest.mark.usefixtures("py_launcher")
def test_kernel_failure_is_engine_incompatible(tmp_path: Path):
    _provision(tmp_path / "rt", PROBE.format(ok="False", err='"no kernel image"'))
    r = check_runtime("x", tmp_path / "rt", tmp_path / "ws")
    assert r.status is CheckStatus.FAIL and r.code == "ENGINE_INCOMPATIBLE"
    assert "no kernel image" in r.message


@pytest.mark.usefixtures("py_launcher")
def test_probe_crash_is_engine_incompatible(tmp_path: Path):
    _provision(tmp_path / "rt", "import sys; sys.stderr.write('dll load failed'); sys.exit(1)")
    r = check_runtime("x", tmp_path / "rt", tmp_path / "ws")
    assert r.status is CheckStatus.FAIL and r.code == "ENGINE_INCOMPATIBLE"
    assert "dll load failed" in r.message
