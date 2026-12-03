"""Task lifecycle (spec §8.2, ADR 018): start, idempotent commit, failure/retry, recovery.

Single worker: no leases. Every step is a short transaction on the caller's session; the
caller commits. Inference happens outside, in ``claim.work_dir``.
"""

from __future__ import annotations

import json
import math
import random
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.events import emit_event
from babelith.application.expansion import after_success, outputs_intact
from babelith.application.issues import has_open_blockers, has_open_warnings
from babelith.config.settings import ExecutionSettings
from babelith.domain.errors import ErrorCode, is_retryable
from babelith.domain.ids import from_iso, new_id, to_iso, utcnow_iso
from babelith.domain.states import DesiredState, JobState, TaskState
from babelith.engines.supervisor import kill_orphans
from babelith.infrastructure.artifacts import promote, record_output, verify
from babelith.infrastructure.db.models import (
    Artifact,
    Job,
    Task,
    TaskAttempt,
    TaskDependency,
    TaskOutput,
)
from babelith.infrastructure.workspace import Workspace, safe_join
from babelith.util.faults import crash_point

MAX_INTERRUPTIONS = 5
BACKOFF_S = (5.0, 15.0)
_TERMINAL_JOB = {
    JobState.completed, JobState.completed_with_warnings, JobState.cancelled, JobState.failed,
}  # fmt: skip
_FINISHED_JOB = {JobState.completed, JobState.completed_with_warnings}
_OPEN_TASK = {TaskState.pending, TaskState.ready, TaskState.running, TaskState.retry_wait}
_TERMINAL_TASK = {TaskState.succeeded, TaskState.failed, TaskState.cancelled}


@dataclass(frozen=True)
class Claim:
    task_id: str
    attempt_id: str
    attempt_no: int
    work_dir: Path


@dataclass(frozen=True)
class RecoveryReport:
    killed_runtimes: int
    interrupted_tasks: int
    corrupt_artifacts: int
    sampled_artifacts: int = 0  # of finished jobs (ADR 0008 §6)
    corrupt_finished: int = 0


Output = tuple[str, Path, str, str]  # (role, file, artifact type, ext)


# --------------------------------------------------------------------------- helpers
def _deps(session: Session, task_id: str) -> list[Task]:
    ids = session.scalars(
        select(TaskDependency.depends_on_task_id).where(TaskDependency.task_id == task_id)
    ).all()
    return [t for i in ids if (t := session.get(Task, i)) is not None]


def _dependents(session: Session, task_id: str) -> list[Task]:
    ids = session.scalars(
        select(TaskDependency.task_id).where(TaskDependency.depends_on_task_id == task_id)
    ).all()
    return [t for i in ids if (t := session.get(Task, i)) is not None]


def _descendants(session: Session, task_id: str) -> list[Task]:
    seen: dict[str, Task] = {}
    stack = [task_id]
    while stack:
        for t in _dependents(session, stack.pop()):
            if t.id not in seen:
                seen[t.id] = t
                stack.append(t.id)
    return list(seen.values())


def _job_tasks(session: Session, job_id: str) -> list[Task]:
    return list(session.scalars(select(Task).where(Task.job_id == job_id)))


def _set_task(task: Task, state: TaskState) -> None:
    task.state = state
    task.updated_at = utcnow_iso()


def _clear_outputs(session: Session, task: Task) -> None:
    for o in session.scalars(select(TaskOutput).where(TaskOutput.task_id == task.id)).all():
        session.delete(o)
    task.fingerprint = None


def _rm(work_dir: Path) -> None:
    shutil.rmtree(work_dir, ignore_errors=True)


def _end_attempt(att: TaskAttempt | None, status: str, code: str | None = None,
                 metrics: dict[str, Any] | None = None) -> None:  # fmt: skip
    if att is None:
        return
    att.status = status
    att.error_code = code
    att.ended_at = utcnow_iso()
    if metrics is not None:
        att.metrics_json = json.dumps(metrics, ensure_ascii=False, default=str)


def _fail_terminal(session: Session, task: Task, code: ErrorCode, message: str) -> None:
    _set_task(task, TaskState.failed)
    task.last_error_code = str(code)
    task.last_error = message
    for d in _descendants(session, task.id):
        if d.state in (TaskState.pending, TaskState.ready):
            _set_task(d, TaskState.blocked)
    job = session.get(Job, task.job_id)
    if job is not None:
        job.last_error_code = str(code)
        job.last_error = f"{task.stage}: {message}"
    update_job_completion(session, task.job_id)


# --------------------------------------------------------------------------- public API
def refresh_readiness(session: Session, now: datetime) -> None:
    now_iso = to_iso(now)
    candidates = session.scalars(
        select(Task).where(
            Task.state.in_([TaskState.pending, TaskState.ready, TaskState.retry_wait])
        )
    ).all()
    for t in candidates:
        if t.state == TaskState.retry_wait:
            if t.available_at <= now_iso:
                _set_task(t, TaskState.ready)
            continue
        deps = _deps(session, t.id)
        if any(d.state in (TaskState.failed, TaskState.blocked) for d in deps):
            _set_task(t, TaskState.blocked)
        elif t.state == TaskState.pending and all(d.state == TaskState.succeeded for d in deps):
            _set_task(t, TaskState.ready)
            t.available_at = now_iso
    session.flush()


def start_task(
    session: Session,
    ws: Workspace,
    task_id: str,
    worker_session_id: str,
    settings: ExecutionSettings,
    now: datetime,
) -> Claim | None:
    task = session.get(Task, task_id)
    job = session.get(Job, task.job_id) if task is not None else None
    if task is None or job is None:
        return None
    if job.desired_state != DesiredState.active or job.state in _TERMINAL_JOB:
        return None
    if task.state != TaskState.ready or from_iso(task.available_at) > now:
        return None
    free_mb = shutil.disk_usage(ws.root).free // (1024 * 1024)
    if free_mb < settings.min_free_disk_mb:
        msg = f"espaço livre {free_mb} MB < mínimo {settings.min_free_disk_mb} MB em {ws.root}"
        if job.state == JobState.queued:
            job.state = JobState.running
        _fail_terminal(session, task, ErrorCode.DISK_FULL, msg)
        emit_event(session, job.id, "task_failed",
                   {"stage": task.stage, "code": "DISK_FULL", "retry": False}, task.id)  # fmt: skip
        session.flush()
        return None
    task.attempt_count += 1
    _set_task(task, TaskState.running)
    att = TaskAttempt(
        id=new_id("att"), task_id=task.id, attempt_no=task.attempt_count,
        worker_session_id=worker_session_id, config_effective_json=job.profile_snapshot_json,
        started_at=utcnow_iso(), ended_at=None, status="running", error_code=None, log_ref=None,
        metrics_json="{}",
    )  # fmt: skip
    session.add(att)
    if job.state == JobState.queued:
        job.state = JobState.running
    job.updated_at = utcnow_iso()
    work_dir = safe_join(ws.tmp_dir, job.id, task.id, att.id)
    work_dir.mkdir(parents=True, exist_ok=True)
    emit_event(session, job.id, "task_started",
               {"stage": task.stage, "attempt": task.attempt_count}, task.id)  # fmt: skip
    session.flush()
    return Claim(task.id, att.id, task.attempt_count, work_dir)


def _still_owned(session: Session, claim: Claim) -> tuple[Task, TaskAttempt, Job] | None:
    task = session.get(Task, claim.task_id)
    att = session.get(TaskAttempt, claim.attempt_id)
    job = session.get(Job, task.job_id) if task is not None else None
    if task is None or att is None or job is None:
        return None
    if task.state != TaskState.running or att.status != "running":
        return None
    if job.desired_state == DesiredState.cancelled or job.state in (
        JobState.cancelling, JobState.cancelled,
    ):  # fmt: skip
        return None
    return task, att, job


def _abandon(session: Session, claim: Claim) -> None:
    task = session.get(Task, claim.task_id)
    att = session.get(TaskAttempt, claim.attempt_id)
    if att is not None and att.status == "running":
        _end_attempt(att, "cancelled", str(ErrorCode.CANCELLED))
    if task is not None:
        job = session.get(Job, task.job_id)
        if (
            task.state == TaskState.running
            and job is not None
            and (job.desired_state == DesiredState.cancelled)
        ):
            _set_task(task, TaskState.cancelled)
        update_job_completion(session, task.job_id)
    _rm(claim.work_dir)
    session.flush()


def commit_task(
    session: Session,
    ws: Workspace,
    claim: Claim,
    outputs: list[Output],
    fingerprint: str,
    metrics: dict[str, Any],
) -> bool:
    """Promote outputs, then commit only if this attempt still owns the task (§8.2 step 5)."""
    arts = [(role, promote(session, ws, path, typ, ext)) for role, path, typ, ext in outputs]
    stage = getattr(session.get(Task, claim.task_id), "stage", None)
    crash_point("commit.after_promote", stage)  # files renamed, nothing committed (§8.2)
    owned = _still_owned(session, claim)
    if owned is None:
        _abandon(session, claim)
        return False
    task, att, job = owned
    for role, art in arts:
        record_output(session, task.id, role, art)
    task.fingerprint = fingerprint
    task.last_error_code = task.last_error = None
    _set_task(task, TaskState.succeeded)
    _end_attempt(att, "succeeded", metrics=metrics)
    emit_event(session, job.id, "task_succeeded",
               {"stage": task.stage, "outputs": [a.sha256 for _, a in arts]}, task.id)  # fmt: skip
    after_success(session, ws, task)
    update_job_completion(session, job.id)
    _rm(claim.work_dir)
    crash_point("commit.before_db_commit", stage)
    session.flush()
    return True


def _backoff_s(attempt_no: int, rng: random.Random) -> float:
    return BACKOFF_S[min(attempt_no - 1, len(BACKOFF_S) - 1)] * rng.uniform(0.8, 1.2)


def fail_task(
    session: Session,
    claim: Claim,
    code: ErrorCode,
    message: str,
    settings: ExecutionSettings,
    rng: random.Random,
    now: datetime,
) -> None:
    del settings  # max_attempts is frozen on the task at planning time
    task = session.get(Task, claim.task_id)
    att = session.get(TaskAttempt, claim.attempt_id)
    if task is None:
        return
    job = session.get(Job, task.job_id)
    # CANCELLED only means "user cancelled" when the job says so; a runtime killed for any
    # other reason (e.g. a stale cancel) is a transient failure of this attempt.
    cancelled = job is not None and job.desired_state == DesiredState.cancelled
    retryable = is_retryable(code) or code == ErrorCode.CANCELLED
    _end_attempt(att, "cancelled" if cancelled else "failed", str(code))
    if task.state != TaskState.running:
        session.flush()
        return
    retry = False
    if cancelled:
        _set_task(task, TaskState.cancelled)
        update_job_completion(session, task.job_id)
        _rm(claim.work_dir)  # spec §8.2: cancelamento encerra filhos e arquivos temporários
    elif retryable and task.attempt_count < task.max_attempts:
        retry = True
        task.last_error_code, task.last_error = str(code), message
        _set_task(task, TaskState.retry_wait)
        task.available_at = to_iso(now + timedelta(seconds=_backoff_s(task.attempt_count, rng)))
        update_job_completion(session, task.job_id)
    else:
        _fail_terminal(session, task, code, message)
    emit_event(session, task.job_id, "task_failed",
               {"stage": task.stage, "code": str(code), "retry": retry}, task.id)  # fmt: skip
    session.flush()


def update_job_completion(session: Session, job_id: str) -> None:
    job = session.get(Job, job_id)
    if job is None:
        return
    tasks = _job_tasks(session, job_id)
    running = any(t.state == TaskState.running for t in tasks)
    job.progress_done = sum(1 for t in tasks if t.state == TaskState.succeeded)
    job.updated_at = utcnow_iso()
    if job.state == JobState.cancelling and not running:
        for t in tasks:
            if t.state not in _TERMINAL_TASK:
                _set_task(t, TaskState.cancelled)
        job.state = JobState.cancelled
    elif job.state in _TERMINAL_JOB:
        pass
    elif tasks and all(t.state == TaskState.succeeded for t in tasks):
        # also from pausing/paused: nothing left to run. Open issues decide the flavour.
        if has_open_blockers(session, job_id):
            job.state = JobState.needs_review
        elif has_open_warnings(session, job_id):
            job.state = JobState.completed_with_warnings
        else:
            job.state = JobState.completed
    elif not any(t.state in _OPEN_TASK for t in tasks) and any(
        t.state == TaskState.failed for t in tasks
    ):
        job.state = JobState.failed
        emit_event(session, job.id, "job_failed", {"code": job.last_error_code})
    elif job.state == JobState.pausing and not running:
        job.state = JobState.paused
    session.flush()


def try_cache_hit(
    session: Session,
    ws: Workspace,
    claim: Claim,
    fingerprint: str,
    required_roles: frozenset[str] = frozenset(),
) -> bool:
    """Reuse a succeeded task with the same fingerprint whose outputs are intact and cover
    ``required_roles`` (a donor from an older output contract, e.g. M1, is not reused)."""
    task = session.get(Task, claim.task_id)
    if task is None:
        return False
    donors = session.scalars(
        select(Task).where(
            Task.fingerprint == fingerprint,
            Task.stage == task.stage,
            Task.state == TaskState.succeeded,
            Task.id != task.id,
        )
    ).all()
    for donor in donors:
        outs = session.scalars(select(TaskOutput).where(TaskOutput.task_id == donor.id)).all()
        arts = [(o, session.get(Artifact, o.artifact_id)) for o in outs]
        if not arts or any(a is None or not verify(session, ws, a) for _, a in arts):
            continue
        if not required_roles <= {o.role for o, _ in arts}:
            continue
        if not outputs_intact(session, ws, donor):  # its WAVs were deleted from the cache
            continue
        owned = _still_owned(session, claim)
        if owned is None:
            _abandon(session, claim)
            return False
        task, att, job = owned
        for o, a in arts:
            assert a is not None
            record_output(session, task.id, o.role, a, o.idx)
        task.fingerprint = fingerprint
        _set_task(task, TaskState.succeeded)
        _end_attempt(att, "succeeded", metrics={"cache_hit": True, "donor_task": donor.id})
        emit_event(session, job.id, "cache_hit", {"stage": task.stage, "donor": donor.id}, task.id)
        after_success(session, ws, task)
        update_job_completion(session, job.id)
        _rm(claim.work_dir)
        session.flush()
        return True
    return False


def _interrupt(session: Session, ws: Workspace, att: TaskAttempt) -> bool:
    task = session.get(Task, att.task_id)
    _end_attempt(att, "interrupted")
    if task is None:
        return False
    _rm(ws.tmp_dir / task.job_id / task.id / att.id)  # partial output of a dead attempt
    if task.state != TaskState.running:
        return False
    task.attempt_count = max(0, task.attempt_count - 1)
    task.interrupted_count += 1
    job = session.get(Job, task.job_id)
    emit_event(session, task.job_id, "task_interrupted",
               {"stage": task.stage, "count": task.interrupted_count}, task.id)  # fmt: skip
    if job is not None and job.desired_state == DesiredState.cancelled:
        _set_task(task, TaskState.cancelled)
        update_job_completion(session, task.job_id)
    elif task.interrupted_count > MAX_INTERRUPTIONS:
        _fail_terminal(session, task, ErrorCode.UNKNOWN,
                       f"interrompida repetidamente ({task.interrupted_count}x)")  # fmt: skip
    else:
        _set_task(task, TaskState.ready)
        task.available_at = utcnow_iso()
        update_job_completion(session, task.job_id)
    return True


def _invalidate(session: Session, tasks: Iterable[Task]) -> None:
    for t in tasks:
        _clear_outputs(session, t)
        if t.state in (TaskState.succeeded, TaskState.ready, TaskState.retry_wait):
            _set_task(t, TaskState.pending)


def reset_tasks(session: Session, tasks: Iterable[Task]) -> None:
    """Back to ``pending`` with no outputs, no fingerprint and a fresh attempt budget (a user
    edit invalidated them, ADR 0006 §6). Never called on a running task."""
    now = utcnow_iso()
    for t in tasks:
        if t.state == TaskState.running:
            raise ValueError(f"task em execução: {t.id}")
        _clear_outputs(session, t)
        t.attempt_count = 0
        t.available_at = now
        t.last_error_code = t.last_error = None
        _set_task(t, TaskState.pending)
    session.flush()


def recover(
    session: Session,
    ws: Workspace,
    worker_session_id: str,
    *,
    sample: float = 0.0,
    max_bytes: int = 0,
    rng: random.Random | None = None,
) -> RecoveryReport:
    killed = kill_orphans(ws)
    interrupted = 0
    stale = session.scalars(
        select(TaskAttempt).where(
            TaskAttempt.status == "running", TaskAttempt.worker_session_id != worker_session_id
        )
    ).all()
    for att in stale:
        interrupted += int(_interrupt(session, ws, att))
    corrupt = 0
    open_jobs = session.scalars(select(Job).where(Job.state.not_in(list(_TERMINAL_JOB)))).all()
    for job in open_jobs:
        for task in _job_tasks(session, job.id):
            if task.state != TaskState.succeeded:
                continue
            outs = session.scalars(select(TaskOutput).where(TaskOutput.task_id == task.id)).all()
            bad = [
                o for o in outs
                if (a := session.get(Artifact, o.artifact_id)) is None or not verify(session, ws, a)
            ]  # fmt: skip
            if not bad:
                continue
            corrupt += len(bad)
            requeue_corrupt(session, task, len(bad), finished=False)
        update_job_completion(session, job.id)
    sampled, corrupt_finished = _sample_finished(session, ws, sample, max_bytes,
                                                 rng or random.Random())  # fmt: skip
    session.flush()
    return RecoveryReport(killed, interrupted, corrupt, sampled, corrupt_finished)


def requeue_corrupt(session: Session, task: Task, n_outputs: int, *, finished: bool) -> None:
    """A succeeded task lost an output: redo it and invalidate its descendants. A finished job
    goes back to ``queued`` (exports already written are never touched)."""
    _invalidate(session, [task])
    _set_task(task, TaskState.ready)
    task.available_at = utcnow_iso()
    _invalidate(session, _descendants(session, task.id))
    job = session.get(Job, task.job_id)
    if finished and job is not None:
        job.state = JobState.queued
        job.desired_state = DesiredState.active
        job.updated_at = utcnow_iso()
    emit_event(session, task.job_id, "artifact_corrupt",
               {"stage": task.stage, "outputs": n_outputs, "finished": finished},
               task.id)  # fmt: skip
    update_job_completion(session, task.job_id)


def _sample_finished(
    session: Session, ws: Workspace, sample: float, max_bytes: int, rng: random.Random
) -> tuple[int, int]:
    """Hash a random sample of the artifacts of completed jobs, within ``max_bytes``. Cancelled
    and failed jobs are left alone: requeueing would revive a job the user stopped."""
    if sample <= 0 or max_bytes <= 0:
        return 0, 0
    rows = session.execute(
        select(Artifact.id, Task.id)
        .join(TaskOutput, TaskOutput.artifact_id == Artifact.id)
        .join(Task, Task.id == TaskOutput.task_id)
        .join(Job, Job.id == Task.job_id)
        .where(Job.state.in_(list(_FINISHED_JOB)), Task.state == TaskState.succeeded)
        .order_by(Artifact.id, Task.id)
    ).all()
    owners: dict[str, list[str]] = {}
    for art_id, task_id in rows:
        owners.setdefault(art_id, []).append(task_id)
    ids = sorted(owners)
    chosen = rng.sample(ids, math.ceil(sample * len(ids)))
    used = checked = corrupt = 0
    for art_id in chosen:
        art = session.get(Artifact, art_id)
        if art is None or used + art.size > max_bytes:
            break
        used += art.size
        checked += 1
        if verify(session, ws, art):
            continue
        for task_id in owners[art_id]:
            task = session.get(Task, task_id)
            if task is not None and task.state == TaskState.succeeded:
                corrupt += 1
                requeue_corrupt(session, task, 1, finished=True)
    return checked, corrupt
