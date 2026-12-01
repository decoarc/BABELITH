from babelith.domain.states import (
    JobState,
    TaskState,
    can_transition_job,
    can_transition_task,
)


def test_job_diagram_edges() -> None:
    assert can_transition_job(JobState.queued, JobState.running)
    assert can_transition_job(JobState.cancelled, JobState.queued)  # resume explícito
    assert can_transition_job(JobState.failed, JobState.queued)  # retry explícito
    assert can_transition_job(JobState.running, JobState.completed_with_warnings)
    assert can_transition_job(JobState.needs_review, JobState.queued)
    assert not can_transition_job(JobState.completed, JobState.running)
    assert not can_transition_job(JobState.paused, JobState.running)  # passa por queued
    assert not can_transition_job(JobState.pausing, JobState.running)


def test_task_interrupted_goes_back_to_ready() -> None:
    assert can_transition_task(TaskState.running, TaskState.ready)
    assert can_transition_task(TaskState.failed, TaskState.ready)
    assert can_transition_task(TaskState.blocked, TaskState.pending)
    assert not can_transition_task(TaskState.succeeded, TaskState.running)
    assert not can_transition_task(TaskState.pending, TaskState.running)
