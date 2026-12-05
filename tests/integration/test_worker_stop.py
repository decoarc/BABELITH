"""Graceful stop through ``<ws>/worker.stop`` and the worker state file (ADR 0009 §5)."""

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from sqlalchemy import select
from test_worker import import_and_create, make_ctx

from babelith.application.worker import Worker, WorkerSummary
from babelith.infrastructure.db.models import JobEvent, Task, TaskAttempt

pytestmark = pytest.mark.ffmpeg


def _run_in_thread(w: Worker) -> tuple[threading.Thread, list[WorkerSummary]]:
    out: list[WorkerSummary] = []
    th = threading.Thread(target=lambda: out.append(w.run(until_idle=False)), daemon=True)
    th.start()
    return th, out


def _wait(cond: Callable[[], bool], timeout_s: float = 60) -> None:
    deadline = time.monotonic() + timeout_s
    while not cond():
        assert time.monotonic() < deadline, "timeout"
        time.sleep(0.05)


def test_stop_file_ends_run_between_tasks(tmp_path: Path, video_with_audio: Path) -> None:
    ctx = make_ctx(tmp_path)
    import_and_create(ctx, video_with_audio, n_jobs=2)

    def one_done() -> bool:
        with ctx.session() as s:
            q = select(JobEvent.id).where(JobEvent.event_type == "task_succeeded")
            return s.scalars(q).first() is not None

    th, out = _run_in_thread(Worker(ctx, poll_s=0.05))
    _wait(one_done)
    ctx.ws.stop_path.touch()
    th.join(60)
    assert not th.is_alive()
    assert out[0].stopped_by_request is True
    assert not ctx.ws.stop_path.exists()
    assert not ctx.ws.worker_state_path.exists()
    with ctx.session() as s:
        assert not s.scalars(select(Task).where(Task.state == "running")).all()
        assert not s.scalars(select(TaskAttempt).where(TaskAttempt.status == "interrupted")).all()


def test_stale_stop_file_is_ignored_at_start(tmp_path: Path, video_with_audio: Path) -> None:
    ctx = make_ctx(tmp_path)
    import_and_create(ctx, video_with_audio)
    ctx.ws.stop_path.touch()
    s = Worker(ctx, poll_s=0.05).run(until_idle=True)
    assert s.stopped_by_request is False
    assert s.tasks_succeeded > 0
    assert not ctx.ws.stop_path.exists()


def test_worker_state_reports_quota_suspension_and_stop_is_prompt(
    tmp_path: Path, video_with_audio: Path
) -> None:
    ctx = make_ctx(tmp_path)
    import_and_create(ctx, video_with_audio)
    ctx.settings.execution.workspace_quota_mb = 1
    (ctx.ws.tmp_dir / "lastro.bin").write_bytes(b"\0" * (2 * 1024 * 1024))
    w = Worker(ctx, poll_s=0.05)
    th, out = _run_in_thread(w)

    def suspended() -> bool:
        p = ctx.ws.worker_state_path
        return p.exists() and json.loads(p.read_text("utf-8"))["suspended_reason"] == "quota"

    _wait(suspended, 30)
    state = json.loads(ctx.ws.worker_state_path.read_text("utf-8"))
    assert state["session"] == w.session_id
    t0 = time.monotonic()
    ctx.ws.stop_path.touch()
    th.join(10)
    assert not th.is_alive() and time.monotonic() - t0 < 5
    assert out[0].stopped_by_request is True
    assert out[0].suspended_reason == "quota"


def test_worker_state_while_running(tmp_path: Path, video_with_audio: Path) -> None:
    ctx = make_ctx(tmp_path)
    w = Worker(ctx, poll_s=0.05)
    th, _ = _run_in_thread(w)
    _wait(lambda: ctx.ws.worker_state_path.exists(), 30)
    state = json.loads(ctx.ws.worker_state_path.read_text("utf-8"))
    assert state["suspended_reason"] is None and state["pid"] > 0
    ctx.ws.stop_path.touch()
    th.join(10)
    assert not th.is_alive()
