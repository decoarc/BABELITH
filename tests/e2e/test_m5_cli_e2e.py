"""M5 end-to-end through the real CLI: full mode (… → tts → fit → mix), verified MKV export
checked by the M5 gate; a worker killed mid-TTS still fits and mixes exactly once."""

import json
import subprocess
import time
from pathlib import Path

import pytest
from sqlalchemy import select
from test_m4_cli_e2e import _env, _kill_tree, _profiles, _tts_succeeded, cli

from babelith.application.context import open_context
from babelith.application.jobs import job_tasks
from babelith.bench.m5_gate import collect, evaluate_m5_gate
from babelith.infrastructure.db.models import TaskAttempt

REPO = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.ffmpeg, pytest.mark.slow]


def _create_full(ws: Path, env: dict[str, str], media: Path) -> str:
    r = cli(ws, env, "import", str(media), "--json")
    assert r.returncode == 0, r.stderr
    media_id = json.loads(r.stdout)["items"][0]["media_id"]
    r = cli(ws, env, "jobs", "create", "--media", media_id, "--source", "en", "--target",
            "pt-BR", "--profile", "fake", "--mode", "full", "--json")  # fmt: skip
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["id"]


def _export_and_gate(ws: Path, env: dict[str, str], job_id: str) -> dict[str, bool]:
    r = cli(ws, env, "export", job_id, "--json")
    assert r.returncode == 0, r.stderr
    paths = [Path(p) for p in json.loads(r.stdout)["paths"]]
    ctx = open_context(ws)
    with ctx.session() as s:
        snap = collect(s, ctx.ws, job_id, paths)
    return evaluate_m5_gate(snap)


def test_full_mode_export_passes_the_gate(tmp_path: Path, video_lesson_1min: Path) -> None:
    ws = tmp_path / "ws 明 ação"
    env = _env(_profiles(tmp_path))
    job_id = _create_full(ws, env, video_lesson_1min)
    r = cli(ws, env, "worker", "run", "--until-idle", "--json")
    assert r.returncode == 0, r.stderr
    st = json.loads(cli(ws, env, "jobs", "status", job_id, "--json").stdout)
    assert st["state"] == "completed", st
    checks = _export_and_gate(ws, env, job_id)
    assert all(checks.values()), checks


def test_kill_mid_tts_then_fit_and_mix_once(tmp_path: Path, video_lesson_1min: Path) -> None:
    ws = tmp_path / "ws 明"
    env = _env(_profiles(tmp_path, {"delay_ms": 4000}, upt=1))
    job_id = _create_full(ws, env, video_lesson_1min)
    worker = ["uv", "run", "--frozen", "babelith", "--workspace", str(ws), "worker", "run"]
    proc = subprocess.Popen(worker, cwd=REPO, env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)  # fmt: skip
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline and _tts_succeeded(ws, job_id) < 1:
        time.sleep(0.2)
    time.sleep(1.0)  # inside the next batch's 4 s request
    _kill_tree(proc)
    assert _tts_succeeded(ws, job_id) >= 1
    r = cli(ws, env, "worker", "run", "--until-idle", "--json")
    assert r.returncode == 0, r.stderr
    ctx = open_context(ws)
    with ctx.session() as s:
        for stage in ("fit", "mix"):
            (task,) = [t for t in job_tasks(s, job_id) if t.stage == stage]
            statuses = [a.status for a in s.scalars(
                select(TaskAttempt).where(TaskAttempt.task_id == task.id))]  # fmt: skip
            assert statuses == ["succeeded"], (stage, statuses)
    checks = _export_and_gate(ws, env, job_id)
    assert all(checks.values()), checks
