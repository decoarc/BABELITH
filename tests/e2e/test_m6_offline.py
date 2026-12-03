"""M6 offline (ADR 0008 §9): a whole course runs with every non-loopback connection blocked in
the core and in the runtimes (tests/offline/sitecustomize.py, loaded through PYTHONPATH)."""

import os
import subprocess
from pathlib import Path

import pytest
from test_m4_cli_e2e import _env, cli
from test_m6_course_faults import (
    assert_course_healthy,
    create_course_jobs,
    import_course,
    make_course,
    ok,
    profiles,
)

REPO = Path(__file__).resolve().parents[2]
GUARD_DIR = REPO / "tests" / "offline"
pytestmark = [pytest.mark.ffmpeg, pytest.mark.slow]
PROBE = "import socket; socket.create_connection(('1.1.1.1', 53), 2)"


def offline_env(base: dict[str, str]) -> dict[str, str]:
    path = os.pathsep.join(p for p in (str(GUARD_DIR), base.get("PYTHONPATH", "")) if p)
    return {**base, "BABELITH_TEST_NO_NETWORK": "1", "PYTHONPATH": path}


def _probe(cmd: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run([*cmd, "-c", PROBE], cwd=REPO, env=env, capture_output=True,
                          text=True, timeout=120)  # fmt: skip


def test_guard_blocks_core_and_runtime_interpreters() -> None:
    env = offline_env(dict(os.environ))
    for cmd in (
        ["uv", "run", "--frozen", "python"],
        ["uv", "run", "--project", str(REPO / "runtimes" / "fake"), "--frozen", "python"],
    ):
        r = _probe(cmd, env)
        assert r.returncode != 0 and "network blocked by test" in r.stderr, (cmd, r.stderr)


def test_full_course_runs_with_network_blocked(tmp_path: Path, video_lesson_1min: Path) -> None:
    ws = tmp_path / "ws 明"
    env = offline_env(_env(profiles(tmp_path)))
    cid = import_course(ws, env, make_course(tmp_path, video_lesson_1min, ("01 a.mp4", "02 b.mp4")))
    ids = create_course_jobs(ws, env, cid)
    ok(cli(ws, env, "worker", "run", "--until-idle", "--json"))
    assert_course_healthy(ws, env, cid)
    for job_id in ids:
        ok(cli(ws, env, "export", job_id, "--json"))
