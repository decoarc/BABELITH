from babelith.application.worker import choose_batch
from babelith.infrastructure.db.models import Job, Task


def _pair(
    job_id: str, *, jp: int = 0, tp: int = 0, seq: int, created: str = "t"
) -> tuple[Task, Job]:
    job = Job(id=job_id, priority=jp, seq=seq, created_at=created)
    task = Task(id=f"t_{job_id}", job_id=job_id, priority=tp, unit_key="full", created_at="t")
    return task, job


def _pick(*pairs: tuple[Task, Job]) -> str | None:
    return choose_batch(list(pairs), lambda _t, j: j.id)


def test_job_priority_beats_fifo() -> None:
    assert _pick(_pair("old", seq=1), _pair("urgent", jp=10, seq=2)) == "urgent"


def test_job_priority_beats_task_priority() -> None:
    assert _pick(_pair("a", tp=50, seq=1), _pair("b", jp=1, seq=2)) == "b"


def test_seq_breaks_created_at_ties() -> None:
    assert _pick(_pair("second", seq=2, created="x"), _pair("first", seq=1, created="x")) == "first"
