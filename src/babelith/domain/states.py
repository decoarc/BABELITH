"""Job and task states and their allowed transitions (spec §8.1)."""

from enum import StrEnum


class JobState(StrEnum):
    queued = "queued"
    running = "running"
    pausing = "pausing"
    paused = "paused"
    cancelling = "cancelling"
    cancelled = "cancelled"
    failed = "failed"
    needs_review = "needs_review"
    completed = "completed"
    completed_with_warnings = "completed_with_warnings"


class TaskState(StrEnum):
    pending = "pending"
    ready = "ready"
    running = "running"
    retry_wait = "retry_wait"
    succeeded = "succeeded"
    failed = "failed"
    blocked = "blocked"
    cancelled = "cancelled"


class DesiredState(StrEnum):
    active = "active"
    paused = "paused"
    cancelled = "cancelled"


class JobMode(StrEnum):
    subtitles = "subtitles"
    audio = "audio"
    full = "full"


_J = JobState
JOB_TRANSITIONS: frozenset[tuple[JobState, JobState]] = frozenset(
    {
        (_J.queued, _J.running),
        (_J.running, _J.pausing),
        (_J.pausing, _J.paused),
        (_J.paused, _J.queued),
        (_J.running, _J.cancelling),
        (_J.queued, _J.cancelling),
        (_J.paused, _J.cancelling),
        (_J.cancelling, _J.cancelled),
        (_J.cancelled, _J.queued),
        (_J.running, _J.failed),
        (_J.failed, _J.queued),
        (_J.running, _J.needs_review),
        (_J.needs_review, _J.queued),
        (_J.running, _J.completed),
        (_J.running, _J.completed_with_warnings),
    }
)

_T = TaskState
TASK_TRANSITIONS: frozenset[tuple[TaskState, TaskState]] = frozenset(
    {
        (_T.pending, _T.ready),
        (_T.pending, _T.blocked),
        (_T.pending, _T.cancelled),
        (_T.ready, _T.running),
        (_T.ready, _T.cancelled),
        (_T.ready, _T.blocked),
        (_T.running, _T.succeeded),
        (_T.running, _T.failed),
        (_T.running, _T.retry_wait),
        (_T.running, _T.ready),
        (_T.running, _T.cancelled),
        (_T.retry_wait, _T.ready),
        (_T.retry_wait, _T.cancelled),
        (_T.failed, _T.ready),
        (_T.blocked, _T.pending),
        (_T.cancelled, _T.pending),
    }
)


def can_transition_job(src: JobState, dst: JobState) -> bool:
    return (src, dst) in JOB_TRANSITIONS


def can_transition_task(src: TaskState, dst: TaskState) -> bool:
    return (src, dst) in TASK_TRANSITIONS
