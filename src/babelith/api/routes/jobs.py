"""Jobs: list, detail and queue actions (ADR 0009 §7, §11)."""

from __future__ import annotations

from pathlib import PurePath

from fastapi import APIRouter, Request
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from babelith.api.deps import api_state, require
from babelith.api.pagination import LimitQuery, Page, decode_cursor, encode_cursor
from babelith.api.schemas import JobItem, JobOut, Progress, StageOut, TaskOut
from babelith.application.issues import list_issues
from babelith.application.jobs import job_tasks, stage_progress
from babelith.domain.states import TaskState
from babelith.infrastructure.db.models import Job, MediaAsset, Task

router = APIRouter(tags=["jobs"])


def _progress(done: int, total: int) -> Progress:
    return Progress(done=done, total=total or None)


def _item(job: Job, media: MediaAsset, progress: Progress) -> JobItem:
    return JobItem(
        id=job.id, media_id=job.media_id, media_name=PurePath(media.canonical_path).name,
        course_id=media.course_id, state=job.state, desired_state=job.desired_state,
        mode=job.mode, priority=job.priority, source_locale=job.source_locale,
        target_locale=job.target_locale, profile=job.profile_name, progress=progress,
        last_error_code=job.last_error_code, created_at=job.created_at,
    )  # fmt: skip


def job_out(s: Session, job_id: str) -> JobOut:
    job = require(s, Job, job_id, "job")
    media = s.get(MediaAsset, job.media_id)
    assert media is not None
    tasks = job_tasks(s, job.id)
    done = sum(t.state == TaskState.succeeded for t in tasks)
    base = _item(job, media, _progress(done, len(tasks)))
    return JobOut(
        **base.model_dump(), last_error=job.last_error, updated_at=job.updated_at,
        issues_open=len(list_issues(s, job.id)),
        stages=[StageOut(**sp.__dict__) for sp in stage_progress(tasks)],
        tasks=[TaskOut(id=t.id, stage=t.stage, unit_key=t.unit_key, engine_id=t.engine_id,
                       state=t.state, attempts=t.attempt_count,
                       last_error_code=t.last_error_code, last_error=t.last_error)
               for t in tasks],
    )  # fmt: skip


@router.get("/jobs")
def list_jobs(request: Request, state: str | None = None, course: str | None = None,
              limit: int = LimitQuery, cursor: str | None = None) -> Page[JobItem]:  # fmt: skip
    st = api_state(request)
    with st.read() as s:
        q = (select(Job, MediaAsset).join(MediaAsset, MediaAsset.id == Job.media_id)
             .order_by(Job.seq))  # fmt: skip
        if state is not None:
            q = q.where(Job.state == state)
        if course is not None:
            q = q.where(MediaAsset.course_id == course)
        if cursor is not None:
            (after,) = decode_cursor(cursor)
            q = q.where(Job.seq > int(after))
        rows = [(r[0], r[1]) for r in s.execute(q.limit(limit + 1))]
        page = rows[:limit]
        counts = {jid: (int(d or 0), int(n)) for jid, d, n in s.execute(
            select(Task.job_id, func.sum(case((Task.state == TaskState.succeeded, 1), else_=0)),
                   func.count()).where(Task.job_id.in_([j.id for j, _ in page]))
            .group_by(Task.job_id))}  # fmt: skip
        items = [_item(j, m, _progress(*counts.get(j.id, (0, 0)))) for j, m in page]
        nxt = encode_cursor((page[-1][0].seq,)) if len(rows) > limit else None
    return Page[JobItem](items=items, next_cursor=nxt)


@router.get("/jobs/{job_id}")
def get_job(request: Request, job_id: str) -> JobOut:
    with api_state(request).read() as s:
        return job_out(s, job_id)
