"""Jobs: list, detail and queue actions (ADR 0009 §7, §11)."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path, PurePath
from typing import Any, Literal

from fastapi import APIRouter, Header, Request
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from babelith.api.deps import api_state, require
from babelith.api.errors import ApiError
from babelith.api.operations import Operation
from babelith.api.pagination import LimitQuery, Page, decode_cursor, encode_cursor
from babelith.api.schemas import (
    AcceptIn,
    ExistingExportsOut,
    ExportIn,
    ExportResultOut,
    IssueOut,
    JobCreate,
    JobCreateItem,
    JobCreateOut,
    JobItem,
    JobOut,
    OperationRef,
    PriorityIn,
    Progress,
    StageOut,
    TaskOut,
)
from babelith.application.courses import create_course_jobs
from babelith.application.exports import existing_export_files, export_job_result, missing_units
from babelith.application.issues import accept_issue, list_issues
from babelith.application.jobs import (
    JobRequest,
    cancel_job,
    create_job,
    job_tasks,
    pause_job,
    resume_job,
    retry_job,
    set_job_priority,
    stage_progress,
)
from babelith.domain.states import JobMode, JobState, TaskState
from babelith.engines.registry import load_registry
from babelith.infrastructure.db.models import Course, Job, MediaAsset, ReviewIssue, Task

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
              limit: int = LimitQuery, cursor: str | None = None,
              order: Literal["oldest", "newest"] = "oldest") -> Page[JobItem]:  # fmt: skip
    st = api_state(request)
    with st.read() as s:
        q = (select(Job, MediaAsset).join(MediaAsset, MediaAsset.id == Job.media_id)
             .order_by(Job.seq.desc() if order == "newest" else Job.seq))  # fmt: skip
        if state is not None:
            q = q.where(Job.state == state)
        if course is not None:
            q = q.where(MediaAsset.course_id == course)
        if cursor is not None:
            (after,) = decode_cursor(cursor)
            q = q.where(Job.seq < int(after) if order == "newest" else Job.seq > int(after))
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


# ---------------------------------------------------------------- mutations
def _template(body: JobCreate, media_id: str, key: str | None) -> JobRequest:
    return JobRequest(media_id, body.source_locale, body.target_locale, JobMode(body.mode),
                      body.profile, key, body.glossary_id, voice_id=body.voice_id,
                      priority=body.priority)  # fmt: skip


@router.post("/jobs", status_code=201)
def create_jobs(
    request: Request,
    body: JobCreate,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
) -> JobCreateOut:
    st = api_state(request)
    ctx = st.ctx
    if (body.media_id is None) == (body.course_id is None):
        raise ApiError(400, "INVALID_INPUT", "informe media_id ou course_id (um dos dois)")
    registry = load_registry(ctx.engines_path)
    if body.course_id is not None:
        if idempotency_key is not None:
            msg = "Idempotency-Key não vale para um curso (a chave é derivada)"
            raise ApiError(400, "INVALID_INPUT", msg)
        course_id = body.course_id

        def for_course(s: Session) -> list[JobCreateItem]:
            require(s, Course, course_id, "curso")
            items = create_course_jobs(
                s, course_id, _template(body, "", None), ctx.profiles_dir, registry, ctx.settings,
                models_root=ctx.ws.models_dir, voices_dir=ctx.ws.voices_dir, commit=s.commit,
            )  # fmt: skip
            return [JobCreateItem(media_id=i.media_id, job_id=i.job_id, status=i.status,
                                  error_code=i.error_code, message=i.message)
                    for i in items]  # fmt: skip

        return JobCreateOut(items=st.run_write(for_course))
    media_id = body.media_id
    assert media_id is not None

    def for_media(s: Session) -> list[JobCreateItem]:
        require(s, MediaAsset, media_id, "mídia")
        job, created = create_job(
            s, _template(body, media_id, idempotency_key), ctx.profiles_dir, registry,
            ctx.settings, models_root=ctx.ws.models_dir, voices_dir=ctx.ws.voices_dir,
        )  # fmt: skip
        return [JobCreateItem(media_id=media_id, job_id=job.id,
                              status="created" if created else "existing")]  # fmt: skip

    return JobCreateOut(items=st.run_write(for_media))


def _action(request: Request, job_id: str, fn: Callable[[Session, Job], object]) -> JobOut:
    def run(s: Session) -> JobOut:
        fn(s, require(s, Job, job_id, "job"))
        return job_out(s, job_id)

    return api_state(request).run_write(run)


@router.post("/jobs/{job_id}/pause")
def pause(request: Request, job_id: str) -> JobOut:
    return _action(request, job_id, lambda s, j: pause_job(s, j.id))


@router.post("/jobs/{job_id}/resume")
def resume(request: Request, job_id: str) -> JobOut:
    return _action(request, job_id, lambda s, j: resume_job(s, j.id))


@router.post("/jobs/{job_id}/cancel")
def cancel(request: Request, job_id: str) -> JobOut:
    return _action(request, job_id, lambda s, j: cancel_job(s, j.id))


@router.post("/jobs/{job_id}/retry")
def retry(request: Request, job_id: str) -> JobOut:
    ws = api_state(request).ctx.ws
    return _action(request, job_id, lambda s, j: retry_job(s, j.id, ws))


@router.post("/jobs/{job_id}/priority")
def priority(request: Request, job_id: str, body: PriorityIn) -> JobOut:
    return _action(request, job_id, lambda s, j: set_job_priority(s, j.id, body.priority))


def _issue_out(i: ReviewIssue) -> IssueOut:
    return IssueOut(id=i.id, unit_key=i.unit_key, code=i.code, severity=i.severity,
                    message=i.message, excerpt=i.excerpt, start_ms=i.start_ms, end_ms=i.end_ms,
                    status=i.status, resolution=i.resolution)  # fmt: skip


@router.get("/jobs/{job_id}/issues")
def issues(request: Request, job_id: str, status: Literal["open", "accepted", "all"] = "open",
           limit: int = LimitQuery, cursor: str | None = None) -> Page[IssueOut]:  # fmt: skip
    with api_state(request).read() as s:
        require(s, Job, job_id, "job")
        rows = list_issues(s, job_id, None if status == "all" else status)
        start = int(decode_cursor(cursor)[0]) if cursor is not None else 0
        page = [_issue_out(i) for i in rows[start : start + limit]]
    nxt = encode_cursor((start + limit,)) if start + limit < len(rows) else None
    return Page[IssueOut](items=page, next_cursor=nxt)


@router.post("/jobs/{job_id}/issues/{issue_id}/accept")
def accept(request: Request, job_id: str, issue_id: str, body: AcceptIn) -> IssueOut:
    def run(s: Session) -> IssueOut:
        require(s, Job, job_id, "job")
        issue = s.get(ReviewIssue, issue_id)
        if issue is None or issue.job_id != job_id:
            raise ApiError(404, "NOT_FOUND", f"issue não encontrada neste job: {issue_id}")
        return _issue_out(accept_issue(s, job_id, issue_id, body.reason))

    return api_state(request).run_write(run)


@router.post("/jobs/{job_id}/exports", status_code=202)
def export(request: Request, job_id: str, body: ExportIn) -> OperationRef:
    """Export as an operation. ``export_job_result`` only reads the database, so it runs on the
    read-only engine and never holds the worker's write lock during a long mux."""
    st = api_state(request)
    with st.read() as s:
        require(s, Job, job_id, "job")
    exports = st.ctx.ws.exports_dir

    def rel(p: Path) -> str:
        try:
            return p.resolve().relative_to(exports.resolve()).as_posix()
        except ValueError:
            return p.name

    def run(_op: Operation) -> dict[str, Any]:
        with st.read() as s:
            res = export_job_result(s, st.ctx.ws, job_id, body.format)
            job = require(s, Job, job_id, "job")
            missing = missing_units(s, job_id) if job.state == JobState.needs_review else 0
        out = ExportResultOut(job_id=job_id, files=[rel(p) for p in res.paths],
                              manifest=rel(res.manifest) if res.manifest else None,
                              dropped=list(res.dropped), warnings=list(res.warnings),
                              missing_units=missing)  # fmt: skip
        return out.model_dump()

    return OperationRef(operation_id=st.operations.submit("export", run).id)


@router.get("/jobs/{job_id}/exports")
def existing_exports(request: Request, job_id: str) -> ExistingExportsOut:
    st = api_state(request)
    with st.read() as s:
        require(s, Job, job_id, "job")
        directory, paths = existing_export_files(s, st.ctx.ws, job_id)
    return ExistingExportsOut(
        directory=str(directory),
        files=[p.relative_to(st.ctx.ws.exports_dir).as_posix() for p in paths],
    )


@router.post("/jobs/{job_id}/exports/open", status_code=204)
def open_export_directory(request: Request, job_id: str) -> None:
    st = api_state(request)
    with st.read() as s:
        require(s, Job, job_id, "job")
        directory, _ = existing_export_files(s, st.ctx.ws, job_id)
    directory.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(directory)  # pyright: ignore[reportAttributeAccessIssue]
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(directory)])
