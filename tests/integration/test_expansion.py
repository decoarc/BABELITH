from datetime import timedelta
from pathlib import Path

import pytest
from fixtures.db import make_media
from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.expansion import expand_chunks
from babelith.application.jobs import JobRequest, create_job, job_tasks
from babelith.application.tasks import (
    commit_task,
    refresh_readiness,
    start_task,
    try_cache_hit,
)
from babelith.asr.chunking import ChunkPlan, plan_chunks
from babelith.config.settings import ExecutionSettings, Settings
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import utcnow
from babelith.domain.states import JobMode
from babelith.engines.registry import load_registry
from babelith.infrastructure.db.models import Chunk, Job, Task, TaskDependency
from babelith.infrastructure.workspace import Workspace

REPO = Path(__file__).resolve().parents[2]
EXEC = ExecutionSettings(min_free_disk_mb=0)


def _job(s: Session, source: str = "zh-CN", media_id: str | None = None) -> Job:
    mid = media_id or make_media(s).id
    req = JobRequest(mid, source, "pt-BR", JobMode.subtitles, "fake", None)
    reg = load_registry(REPO / "config" / "engines.yaml")
    return create_job(s, req, REPO / "config" / "profiles", reg, Settings())[0]


def _stage(s: Session, job: Job, stage: str) -> list[Task]:
    return [t for t in job_tasks(s, job.id) if t.stage == stage]


def _plan3() -> ChunkPlan:
    return plan_chunks(700_000, [])


def _deps(s: Session, task: Task) -> set[str]:
    rows = s.scalars(select(TaskDependency).where(TaskDependency.task_id == task.id)).all()
    return {s.get(Task, d.depends_on_task_id).stage for d in rows}  # type: ignore[union-attr]


def test_initial_m2_pipeline(db_session: Session) -> None:
    job = _job(db_session)
    st = {t.stage: t.state for t in job_tasks(db_session, job.id)}
    assert st == {"extract_audio": "ready", "plan_chunks": "pending", "merge_transcript": "pending"}
    (plan,) = _stage(db_session, job, "plan_chunks")
    (merge,) = _stage(db_session, job, "merge_transcript")
    assert plan.engine_id == "builtin_cpu" and merge.engine_id == "builtin_cpu"
    assert _deps(db_session, plan) == {"extract_audio"}
    assert _deps(db_session, merge) == {"extract_audio", "plan_chunks"}


def test_detect_language_only_when_auto(db_session: Session) -> None:
    job = _job(db_session, source="auto")
    (det,) = _stage(db_session, job, "detect_language")
    assert det.engine_id == "fake_asr"
    assert _deps(db_session, det) == {"extract_audio", "plan_chunks"}
    (merge,) = _stage(db_session, job, "merge_transcript")
    assert "detect_language" in _deps(db_session, merge)
    en = _job(db_session, source="en", media_id=job.media_id)
    assert _stage(db_session, en, "detect_language") == []


def test_expand_creates_one_asr_task_per_chunk_and_links_merge(db_session: Session) -> None:
    job = _job(db_session, source="auto")
    (plan_task,) = _stage(db_session, job, "plan_chunks")
    assert expand_chunks(db_session, plan_task, _plan3()) == 3
    asr = sorted(_stage(db_session, job, "asr"), key=lambda t: t.unit_key)
    assert [t.unit_key for t in asr] == ["chunk:0000", "chunk:0001", "chunk:0002"]
    assert all(t.engine_id == "fake_asr" and t.state == "pending" for t in asr)
    assert all(_deps(db_session, t) == {"extract_audio", "plan_chunks", "detect_language"}
               for t in asr)  # fmt: skip
    (merge,) = _stage(db_session, job, "merge_transcript")
    merge_deps = db_session.scalars(
        select(TaskDependency.depends_on_task_id).where(TaskDependency.task_id == merge.id)
    ).all()
    assert {t.id for t in asr} <= set(merge_deps)
    chunks = db_session.scalars(select(Chunk).where(Chunk.job_id == job.id)).all()
    assert sorted((c.ordinal, c.task_id) for c in chunks) == [(i, t.id) for i, t in enumerate(asr)]
    assert chunks[0].plan_hash == _plan3().plan_hash
    assert job.progress_total == len(job_tasks(db_session, job.id))


def test_expand_is_idempotent(db_session: Session) -> None:
    job = _job(db_session)
    (plan_task,) = _stage(db_session, job, "plan_chunks")
    expand_chunks(db_session, plan_task, _plan3())
    assert expand_chunks(db_session, plan_task, _plan3()) == 0
    assert len(_stage(db_session, job, "asr")) == 3
    assert len(db_session.scalars(select(Chunk)).all()) == 3


def test_expand_with_different_plan_hash_raises_invalid_output(db_session: Session) -> None:
    job = _job(db_session)
    (plan_task,) = _stage(db_session, job, "plan_chunks")
    expand_chunks(db_session, plan_task, _plan3())
    with pytest.raises(BabelithError) as e:
        expand_chunks(db_session, plan_task, plan_chunks(900_000, []))
    assert e.value.code is ErrorCode.INVALID_OUTPUT


def test_merge_not_ready_until_all_asr_succeeded(db_session: Session) -> None:
    job = _job(db_session)
    for t in job_tasks(db_session, job.id):
        if t.stage in ("extract_audio", "plan_chunks"):
            t.state = "succeeded"
    (plan_task,) = _stage(db_session, job, "plan_chunks")
    expand_chunks(db_session, plan_task, _plan3())
    asr = sorted(_stage(db_session, job, "asr"), key=lambda t: t.unit_key)
    asr[0].state = asr[1].state = "succeeded"
    refresh_readiness(db_session, utcnow() + timedelta(seconds=1))
    (merge,) = _stage(db_session, job, "merge_transcript")
    assert merge.state == "pending" and asr[2].state == "ready"


def _run_plan_task(s: Session, ws: Workspace, job: Job, plan: ChunkPlan, fp: str) -> bool:
    (plan_task,) = _stage(s, job, "plan_chunks")
    plan_task.state = "ready"
    claim = start_task(s, ws, plan_task.id, "wks_t", EXEC, utcnow() + timedelta(seconds=1))
    assert claim is not None
    if try_cache_hit(s, ws, claim, fp):
        return True
    out = claim.work_dir / "chunk_plan.json"
    out.write_text(plan.to_json(), encoding="utf-8")
    assert commit_task(s, ws, claim, [("chunk_plan", out, "chunk_plan", "json")], fp, {})
    return False


def test_commit_of_plan_chunks_expands(db_session: Session, ws: Workspace) -> None:
    job = _job(db_session)
    assert _run_plan_task(db_session, ws, job, _plan3(), "fp1") is False
    assert len(_stage(db_session, job, "asr")) == 3


def test_cache_hit_of_plan_chunks_still_expands(db_session: Session, ws: Workspace) -> None:
    j1 = _job(db_session)
    _run_plan_task(db_session, ws, j1, _plan3(), "fp1")
    j2 = _job(db_session, source="zh-CN", media_id=j1.media_id)
    assert _run_plan_task(db_session, ws, j2, _plan3(), "fp1") is True
    assert len(_stage(db_session, j2, "asr")) == 3
    assert len(db_session.scalars(select(Chunk).where(Chunk.job_id == j2.id)).all()) == 3
