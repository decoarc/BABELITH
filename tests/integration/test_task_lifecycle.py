import random
from datetime import timedelta
from pathlib import Path

import pytest
from fixtures.db import make_job, make_media, make_task
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from babelith.application.jobs import cancel_job, job_tasks, pause_job
from babelith.application.tasks import (
    commit_task,
    fail_task,
    recover,
    refresh_readiness,
    start_task,
    try_cache_hit,
)
from babelith.config.settings import ExecutionSettings, Settings
from babelith.domain.errors import ErrorCode
from babelith.domain.ids import from_iso, utcnow
from babelith.infrastructure.artifacts import artifact_path, promote
from babelith.infrastructure.db.models import (
    Artifact,
    Job,
    JobEvent,
    Task,
    TaskAttempt,
    TaskDependency,
    TaskOutput,
)
from babelith.infrastructure.workspace import Workspace

REPO = Path(__file__).resolve().parents[2]
SETTINGS = Settings()
EXE = SETTINGS.execution
RNG = random.Random(1)


def count(s: Session, model: type) -> int:
    return int(s.scalar(select(func.count()).select_from(model)) or 0)


def write(p: Path, data: bytes) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def new_job(s: Session, sha: str = "0" * 64) -> Job:
    """A two-stage DAG (extract_audio → asr): these tests exercise generic task mechanics, not
    the M2 pipeline shape (covered by test_jobs/test_expansion)."""
    m = make_media(s, sha=sha, path=f"C:/aula {sha[:4]} 明.mp4")
    job = make_job(s, m.id)
    first = make_task(s, job.id, stage="extract_audio", state="ready")
    first.engine_id = "ffmpeg"
    second = make_task(s, job.id, stage="asr", state="pending")
    s.add(TaskDependency(task_id=second.id, depends_on_task_id=first.id))
    job.progress_total = 2
    s.flush()
    return job


def tasks_of(s: Session, job: Job) -> dict[str, Task]:
    return {t.stage: t for t in job_tasks(s, job.id)}


def test_full_success_marks_job_completed(db_session: Session, ws: Workspace) -> None:
    job = new_job(db_session)
    t = tasks_of(db_session, job)
    c = start_task(db_session, ws, t["extract_audio"].id, "wks_a", EXE, utcnow())
    assert c is not None and c.attempt_no == 1 and c.work_dir.is_dir() and job.state == "running"
    out = write(c.work_dir / "audio_16k.wav", b"RIFF")
    assert commit_task(db_session, ws, c, [("audio_16k", out, "audio_pcm16k", "wav")], "fp1", {})
    assert not c.work_dir.exists() and t["extract_audio"].state == "succeeded"
    refresh_readiness(db_session, utcnow())
    assert t["asr"].state == "ready"
    c2 = start_task(db_session, ws, t["asr"].id, "wks_a", EXE, utcnow())
    assert c2 is not None
    commit_task(
        db_session,
        ws,
        c2,
        [("asr", write(c2.work_dir / "a.json", b"{}"), "asr_result", "json")],
        "fp2",
        {},
    )
    assert job.state == "completed" and job.progress_done == 2


def test_commit_is_idempotent_after_crash_between_rename_and_commit(
    db_session: Session, ws: Workspace
) -> None:
    job = new_job(db_session)
    tid = tasks_of(db_session, job)["extract_audio"].id
    c = start_task(db_session, ws, tid, "wks_old", EXE, utcnow())
    assert c is not None
    promote(db_session, ws, write(c.work_dir / "o.wav", b"same"), "audio_pcm16k", "wav")
    rep = recover(db_session, ws, "wks_new")  # rename feito, commit nunca ocorreu
    assert rep.interrupted_tasks == 1
    att = db_session.get(TaskAttempt, c.attempt_id)
    assert att is not None and att.status == "interrupted"
    c2 = start_task(db_session, ws, tid, "wks_new", EXE, utcnow())
    assert c2 is not None and c2.attempt_no == 1  # interrupção não consome tentativa
    out = write(c2.work_dir / "o.wav", b"same")
    assert commit_task(db_session, ws, c2, [("audio_16k", out, "audio_pcm16k", "wav")], "fp", {})
    assert count(db_session, TaskOutput) == 1 and count(db_session, Artifact) == 1


def test_commit_rejected_after_cancel(db_session: Session, ws: Workspace) -> None:
    job = new_job(db_session)
    c = start_task(
        db_session, ws, tasks_of(db_session, job)["extract_audio"].id, "w", EXE, utcnow()
    )
    assert c is not None
    cancel_job(db_session, job.id)
    assert job.state == "cancelling"
    out = write(c.work_dir / "o.wav", b"x")
    assert not commit_task(db_session, ws, c, [("audio_16k", out, "audio_pcm16k", "wav")], "fp", {})
    assert count(db_session, TaskOutput) == 0 and not c.work_dir.exists()
    assert job.state == "cancelled"
    assert {t.state for t in job_tasks(db_session, job.id)} == {"cancelled"}


def test_retry_backoff_then_terminal_failure(db_session: Session, ws: Workspace) -> None:
    job = new_job(db_session)
    task = tasks_of(db_session, job)["extract_audio"]
    now = utcnow()
    for n, base in ((1, 5), (2, 15)):
        c = start_task(db_session, ws, task.id, "w", EXE, now)
        assert c is not None and c.attempt_no == n
        fail_task(db_session, c, ErrorCode.TIMEOUT, "lento", EXE, RNG, now)
        assert task.state == "retry_wait"
        delay = (from_iso(task.available_at) - now).total_seconds()
        assert base * 0.8 - 0.01 <= delay <= base * 1.2 + 0.01
        assert start_task(db_session, ws, task.id, "w", EXE, now) is None  # ainda esperando
        now = from_iso(task.available_at) + timedelta(milliseconds=1)
        refresh_readiness(db_session, now)
        assert task.state == "ready"
    c = start_task(db_session, ws, task.id, "w", EXE, now)
    assert c is not None
    fail_task(db_session, c, ErrorCode.TIMEOUT, "lento", EXE, RNG, now)
    assert task.state == "failed" and task.last_error_code == "TIMEOUT"
    refresh_readiness(db_session, now)
    assert tasks_of(db_session, job)["asr"].state == "blocked"
    assert job.state == "failed" and job.last_error_code == "TIMEOUT"


def test_non_retryable_fails_immediately(db_session: Session, ws: Workspace) -> None:
    job = new_job(db_session)
    t = tasks_of(db_session, job)
    c = start_task(db_session, ws, t["extract_audio"].id, "w", EXE, utcnow())
    assert c is not None
    fail_task(db_session, c, ErrorCode.INVALID_INPUT, "fonte mudou", EXE, RNG, utcnow())
    assert t["extract_audio"].state == "failed" and t["extract_audio"].attempt_count == 1
    refresh_readiness(db_session, utcnow())
    assert t["asr"].state == "blocked" and job.state == "failed"


def test_disk_full_blocks_without_retry(db_session: Session, ws: Workspace) -> None:
    job = new_job(db_session)
    t = tasks_of(db_session, job)["extract_audio"]
    tight = ExecutionSettings(min_free_disk_mb=10**9)
    assert start_task(db_session, ws, t.id, "w", tight, utcnow()) is None
    assert t.state == "failed" and t.last_error_code == "DISK_FULL" and t.attempt_count == 0
    assert job.state == "failed" and job.last_error_code == "DISK_FULL"


def test_interrupt_loop_limit(db_session: Session, ws: Workspace) -> None:
    job = new_job(db_session)
    t = tasks_of(db_session, job)["extract_audio"]
    for i in range(6):
        assert start_task(db_session, ws, t.id, f"wks_{i}", EXE, utcnow()) is not None
        recover(db_session, ws, f"wks_{i + 1}")
    assert t.state == "failed" and t.last_error_code == "UNKNOWN" and t.interrupted_count == 6
    assert job.state == "failed"


def test_recover_invalidates_corrupt_outputs_and_dependents(
    db_session: Session, ws: Workspace
) -> None:
    job = new_job(db_session)
    t = tasks_of(db_session, job)
    c = start_task(db_session, ws, t["extract_audio"].id, "w", EXE, utcnow())
    assert c is not None
    commit_task(
        db_session,
        ws,
        c,
        [("audio_16k", write(c.work_dir / "a.wav", b"a"), "audio_pcm16k", "wav")],
        "f1",
        {},
    )
    refresh_readiness(db_session, utcnow())
    assert t["asr"].state == "ready"  # job aberto: asr ainda não rodou
    art = db_session.scalars(select(Artifact).where(Artifact.type == "audio_pcm16k")).one()
    artifact_path(ws, art).write_bytes(b"corrompido")
    rep = recover(db_session, ws, "wks_new")
    assert rep.corrupt_artifacts == 1
    assert t["extract_audio"].state == "ready" and t["asr"].state == "pending"
    assert count(db_session, TaskOutput) == 0


def test_cache_hit_reuses_outputs(db_session: Session, ws: Workspace) -> None:
    j1, j2 = new_job(db_session, "1" * 64), new_job(db_session, "2" * 64)
    t1 = tasks_of(db_session, j1)["extract_audio"]
    c = start_task(db_session, ws, t1.id, "w", EXE, utcnow())
    assert c is not None
    commit_task(
        db_session,
        ws,
        c,
        [("audio_16k", write(c.work_dir / "a.wav", b"a"), "audio_pcm16k", "wav")],
        "same-fp",
        {},
    )
    t2 = tasks_of(db_session, j2)["extract_audio"]
    c2 = start_task(db_session, ws, t2.id, "w", EXE, utcnow())
    assert c2 is not None
    assert try_cache_hit(db_session, ws, c2, "other-fp") is False
    assert try_cache_hit(db_session, ws, c2, "same-fp") is True
    assert t2.state == "succeeded" and t2.fingerprint == "same-fp"
    outs = db_session.scalars(select(TaskOutput)).all()
    assert len(outs) == 2 and len({o.artifact_id for o in outs}) == 1
    att = db_session.get(TaskAttempt, c2.attempt_id)
    assert att is not None and att.status == "succeeded" and "cache_hit" in att.metrics_json


def test_pause_finishes_current_and_becomes_paused(db_session: Session, ws: Workspace) -> None:
    job = new_job(db_session)
    t = tasks_of(db_session, job)
    c = start_task(db_session, ws, t["extract_audio"].id, "w", EXE, utcnow())
    assert c is not None
    pause_job(db_session, job.id)
    assert job.state == "pausing"
    assert commit_task(
        db_session,
        ws,
        c,
        [("audio_16k", write(c.work_dir / "a.wav", b"a"), "audio_pcm16k", "wav")],
        "f",
        {},
    )
    assert job.state == "paused"
    refresh_readiness(db_session, utcnow())
    assert start_task(db_session, ws, t["asr"].id, "w", EXE, utcnow()) is None  # pausado


@pytest.mark.parametrize("code", [ErrorCode.CANCELLED])
def test_cancelled_failure_is_not_retried(
    db_session: Session, ws: Workspace, code: ErrorCode
) -> None:
    job = new_job(db_session)
    c = start_task(
        db_session, ws, tasks_of(db_session, job)["extract_audio"].id, "w", EXE, utcnow()
    )
    assert c is not None
    cancel_job(db_session, job.id)
    fail_task(db_session, c, code, "cancelado", EXE, RNG, utcnow())
    assert job.state == "cancelled"
    assert {t.state for t in job_tasks(db_session, job.id)} == {"cancelled"}


def test_pause_during_last_task_still_completes(db_session: Session, ws: Workspace) -> None:
    job = new_job(db_session)
    t = tasks_of(db_session, job)
    c = start_task(db_session, ws, t["extract_audio"].id, "w", EXE, utcnow())
    assert c is not None
    out = write(c.work_dir / "a.wav", b"a")
    commit_task(db_session, ws, c, [("audio_16k", out, "audio_pcm16k", "wav")], "f1", {})
    refresh_readiness(db_session, utcnow())
    c2 = start_task(db_session, ws, t["asr"].id, "w", EXE, utcnow())
    assert c2 is not None
    pause_job(db_session, job.id)
    out2 = write(c2.work_dir / "b.json", b"{}")
    assert commit_task(db_session, ws, c2, [("asr", out2, "asr_result", "json")], "f2", {})
    assert job.state == "completed"  # nada mais a fazer: não pode ficar paused/queued para sempre


def test_pause_during_terminal_failure_marks_failed(db_session: Session, ws: Workspace) -> None:
    job = new_job(db_session)
    c = start_task(
        db_session, ws, tasks_of(db_session, job)["extract_audio"].id, "w", EXE, utcnow()
    )
    assert c is not None
    pause_job(db_session, job.id)
    fail_task(db_session, c, ErrorCode.INVALID_INPUT, "fonte mudou", EXE, RNG, utcnow())
    refresh_readiness(db_session, utcnow())
    assert job.state == "failed"  # retry_job precisa enxergar o job como failed


def test_cancelled_and_interrupted_attempts_remove_temp(db_session: Session, ws: Workspace) -> None:
    job = new_job(db_session)
    t = tasks_of(db_session, job)
    c = start_task(db_session, ws, t["extract_audio"].id, "wks_old", EXE, utcnow())
    assert c is not None
    write(c.work_dir / "parcial.wav", b"x")
    recover(db_session, ws, "wks_new")
    assert not c.work_dir.exists()  # tentativa interrompida
    c2 = start_task(db_session, ws, t["extract_audio"].id, "wks_new", EXE, utcnow())
    assert c2 is not None
    write(c2.work_dir / "parcial.wav", b"x")
    cancel_job(db_session, job.id)
    fail_task(db_session, c2, ErrorCode.CANCELLED, "cancelado", EXE, RNG, utcnow())
    assert not c2.work_dir.exists()  # tentativa cancelada


def test_spurious_cancelled_error_on_active_job_is_retried(
    db_session: Session, ws: Workspace
) -> None:
    job = new_job(db_session)
    t = tasks_of(db_session, job)["extract_audio"]
    c = start_task(db_session, ws, t.id, "w", EXE, utcnow())
    assert c is not None
    fail_task(db_session, c, ErrorCode.CANCELLED, "runtime cancelado", EXE, RNG, utcnow())
    assert t.state == "retry_wait" and job.state == "running"  # job não foi cancelado


def finished_job(s: Session, ws: Workspace, sha: str, payload: bytes = b"a") -> Job:
    job = new_job(s, sha=sha)
    for stage, typ in (("extract_audio", "audio_pcm16k"), ("asr", "asr_json")):
        refresh_readiness(s, utcnow())
        task = tasks_of(s, job)[stage]
        c = start_task(s, ws, task.id, "w", EXE, utcnow())
        assert c is not None
        out = write(c.work_dir / f"{stage}.bin", payload + stage.encode() + sha.encode())
        commit_task(s, ws, c, [(stage, out, typ, "bin")], f"fp_{stage}_{sha}", {})
    assert job.state == "completed"
    return job


def test_recovery_samples_finished_jobs_and_requeues_corrupt(
    db_session: Session, ws: Workspace
) -> None:
    job = finished_job(db_session, ws, "1" * 64)
    art = db_session.scalars(select(Artifact).where(Artifact.type == "audio_pcm16k")).one()
    artifact_path(ws, art).write_bytes(b"corrompido")
    rep = recover(db_session, ws, "wks_new", sample=1.0, max_bytes=10**9, rng=random.Random(0))
    assert rep.sampled_artifacts == 2 and rep.corrupt_finished == 1
    t = tasks_of(db_session, job)
    assert job.state == "queued" and job.desired_state == "active"
    assert t["extract_audio"].state == "ready" and t["asr"].state == "pending"
    ev = db_session.scalars(select(JobEvent).where(JobEvent.event_type == "artifact_corrupt")).one()
    assert '"finished": true' in ev.payload_json


def test_recovery_sample_zero_hashes_nothing(
    db_session: Session, ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    import babelith.application.tasks as tasks_mod

    finished_job(db_session, ws, "2" * 64)
    calls: list[str] = []
    real = tasks_mod.verify
    monkeypatch.setattr(tasks_mod, "verify", lambda s, w, a: calls.append(a.id) or real(s, w, a))
    rep = recover(db_session, ws, "wks_new", sample=0.0, max_bytes=10**9)
    assert calls == [] and rep.sampled_artifacts == 0


def test_recovery_respects_max_bytes(db_session: Session, ws: Workspace) -> None:
    for i in range(2):  # 4 artifacts of ~1 KB
        finished_job(db_session, ws, str(i + 3) * 64, payload=b"x" * 1000)
    rep = recover(db_session, ws, "wks_new", sample=1.0, max_bytes=2200, rng=random.Random(0))
    assert rep.sampled_artifacts == 2 and rep.corrupt_finished == 0


def test_recovery_sampling_never_revives_a_cancelled_job(
    db_session: Session, ws: Workspace
) -> None:
    job = new_job(db_session, sha="9" * 64)
    task = tasks_of(db_session, job)["extract_audio"]
    c = start_task(db_session, ws, task.id, "w", EXE, utcnow())
    assert c is not None
    out = write(c.work_dir / "a.bin", b"audio")
    commit_task(db_session, ws, c, [("extract_audio", out, "audio_pcm16k", "bin")], "fp_c", {})
    cancel_job(db_session, job.id)
    assert job.state == "cancelled"
    art = db_session.scalars(select(Artifact).where(Artifact.type == "audio_pcm16k")).one()
    artifact_path(ws, art).write_bytes(b"corrompido")
    rep = recover(db_session, ws, "wks_new", sample=1.0, max_bytes=10**9, rng=random.Random(0))
    assert rep.sampled_artifacts == 0 and rep.corrupt_finished == 0
    assert job.state == "cancelled" and job.desired_state != "active"
