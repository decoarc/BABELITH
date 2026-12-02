import sys
import time
from pathlib import Path

import psutil
import pytest

from babelith.runtimes.invoke import (
    RuntimeCrashed,
    RuntimeOutputInvalid,
    RuntimeTimeout,
    build_runtime_env,
    run_runtime,
)

FAKES = Path(__file__).resolve().parents[1] / "fixtures" / "runtimes"
PY = [sys.executable]


def _sleeper_alive() -> bool:
    for p in psutil.process_iter():
        try:
            if p.cmdline()[-1:] == ["child-sleeper"]:
                return True
        except (psutil.Error, OSError):
            continue
    return False


def test_ok_runtime_returns_output(tmp_path: Path):
    r = run_runtime("fake", "ok.py", {"x": "明暗 ação"}, tmp_path, tmp_path, 30, FAKES, launcher=PY)
    assert r.output == {"x": "明暗 ação"}
    assert r.stderr_log == tmp_path / "stderr.log" and r.pid > 0 and r.wall_s > 0


def test_work_dir_with_unicode_and_spaces(tmp_path: Path):
    wd = tmp_path / "aula 1 — 明暗交界线 ação"
    wd.mkdir()
    r = run_runtime("fake", "ok.py", {"x": "y"}, wd, tmp_path, 30, FAKES, launcher=PY)
    assert r.output == {"x": "y"}


def test_stdout_pollution_does_not_break_protocol(tmp_path: Path):
    r = run_runtime("fake", "noisy.py", {}, tmp_path, tmp_path, 30, FAKES, launcher=PY)
    assert r.output == {"ok": True}


def test_hang_times_out_and_kills_tree(tmp_path: Path):
    with pytest.raises(RuntimeTimeout):
        run_runtime("fake", "hang.py", {}, tmp_path, tmp_path, 2, FAKES, launcher=PY)
    deadline = time.monotonic() + 5
    while _sleeper_alive() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _sleeper_alive()


def test_crash_reports_stderr_tail(tmp_path: Path):
    with pytest.raises(RuntimeCrashed) as e:
        run_runtime("fake", "crash.py", {}, tmp_path, tmp_path, 30, FAKES, launcher=PY)
    assert e.value.returncode == 3 and "boom" in e.value.stderr_tail


def test_exit_zero_without_output_is_invalid(tmp_path: Path):
    with pytest.raises(RuntimeOutputInvalid):
        run_runtime("fake", "noout.py", {}, tmp_path, tmp_path, 30, FAKES, launcher=PY)


def test_missing_launcher_is_crash(tmp_path: Path):
    with pytest.raises(RuntimeCrashed) as e:
        run_runtime(
            "fake", "ok.py", {}, tmp_path, tmp_path, 30, FAKES, launcher=["no-such-launcher-xyz"]
        )
    assert e.value.returncode == -1 and "launcher não encontrado" in e.value.stderr_tail


def test_on_start_receives_pid(tmp_path: Path):
    seen: list[int] = []
    r = run_runtime(
        "fake", "ok.py", {"x": 1}, tmp_path, tmp_path, 30, FAKES, launcher=PY, on_start=seen.append
    )
    assert seen == [r.pid]


def test_runtime_env_is_offline(tmp_path: Path):
    env = build_runtime_env(tmp_path, {})
    assert env["HF_HUB_OFFLINE"] == "1" and env["TRANSFORMERS_OFFLINE"] == "1"
    assert env["HF_HOME"] == str(tmp_path / "models" / "hf")
    assert env["PYTHONUTF8"] == "1" and env["PYTHONIOENCODING"] == "utf-8"
    assert env["BABELITH_LOG_DIR"] == str(tmp_path / "logs" / "runtimes")


def test_runtime_env_drops_parent_virtualenv(tmp_path: Path):
    env = build_runtime_env(tmp_path, {"VIRTUAL_ENV": "C:/x/.venv", "PATH": "p"})
    assert "VIRTUAL_ENV" not in env and env["PATH"] == "p"
