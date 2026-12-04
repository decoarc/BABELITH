import os
import subprocess
import sys

import pytest

from babelith.util.faults import FAULT_ENV, crash_point, fault_matches


def test_unset_env_never_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(FAULT_ENV, raising=False)
    assert not fault_matches("commit.after_promote", "asr")
    crash_point("commit.after_promote", "asr")  # returns


def test_stage_qualifier(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(FAULT_ENV, "x@asr, y")
    assert fault_matches("x", "asr") and not fault_matches("x", "tts")
    assert fault_matches("y", "tts") and fault_matches("y", None)
    assert not fault_matches("z", "asr")


def test_crash_point_exits_86_in_a_subprocess() -> None:
    env = {**os.environ, FAULT_ENV: "x"}
    r = subprocess.run([sys.executable, "-c", "from babelith.util.faults import crash_point;"
                        "crash_point('x'); print('survived')"],
                       env=env, capture_output=True, text=True, timeout=60)  # fmt: skip
    assert r.returncode == 86 and "fault x" in r.stderr and "survived" not in r.stdout
