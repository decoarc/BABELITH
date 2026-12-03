"""Course-level operations (ADR 0008 §2, §7): batch job creation and the course report."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path, PurePath
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from babelith.application.exports import dub_track_path, task_output
from babelith.application.issues import list_issues
from babelith.application.jobs import (
    JobRequest,
    create_job,
    job_tasks,
    normalized_request,
    request_hash,
)
from babelith.application.planning import is_dub_mode
from babelith.config.settings import Settings
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.states import JobState, TaskState
from babelith.dub.fit_doc import FitDoc
from babelith.dub.utterances import UtterancesDoc
from babelith.engines.contracts import EngineDescriptor
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import Artifact, Course, Job, MediaAsset, Task, TaskOutput
from babelith.infrastructure.workspace import Workspace
from babelith.util.natsort import natural_key


@dataclass(frozen=True)
class CourseJobItem:
    media_id: str
    path: str  # relative to the course root, "/" separated
    status: Literal["created", "existing", "failed"]
    job_id: str | None = None
    error_code: str | None = None
    message: str | None = None


def get_course(session: Session, course_id: str) -> Course:
    course = session.get(Course, course_id)
    if course is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"curso não encontrado: {course_id}")
    return course


def relative_path(course: Course, media: MediaAsset) -> str:
    path, root = PurePath(media.canonical_path), PurePath(course.source_root)
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name


def course_media(session: Session, course_id: str) -> list[MediaAsset]:
    """Media of the course in lesson order: natural order of each path component."""
    course = get_course(session, course_id)
    media = session.scalars(select(MediaAsset).where(MediaAsset.course_id == course_id)).all()
    return sorted(
        media,
        key=lambda m: tuple(natural_key(p) for p in relative_path(course, m).split("/")),
    )


def create_course_jobs(
    session: Session,
    course_id: str,
    template: JobRequest,
    profiles_dir: Path,
    registry: dict[str, EngineDescriptor],
    settings: Settings,
    *,
    models_root: Path | None,
    voices_dir: Path | None,
    commit: Callable[[], None],
) -> list[CourseJobItem]:
    """One job per media of the course, in lesson order. Idempotent: the key is derived from
    course, media and request, so a re-run only creates jobs for new media. One media failing
    validation never aborts the others."""
    course = get_course(session, course_id)
    normalized_request(replace(template, media_id="", idempotency_key=None))  # fail fast
    items: list[CourseJobItem] = []
    for media in course_media(session, course_id):
        rel = relative_path(course, media)
        req = replace(template, media_id=media.id, idempotency_key=None)
        key = f"course:{course_id}:{media.id}:{request_hash(req)}"
        try:
            with session.begin_nested():  # a failed item leaves nothing behind
                job, created = create_job(
                    session, replace(req, idempotency_key=key), profiles_dir, registry,
                    settings, models_root=models_root, voices_dir=voices_dir,
                )  # fmt: skip
        except BabelithError as e:
            items.append(CourseJobItem(media.id, rel, "failed", None, str(e.code), e.message))
            continue
        items.append(CourseJobItem(media.id, rel, "created" if created else "existing", job.id))
        commit()
    return items


# ---------------------------------------------------------------- course report (ADR 0008 §7)
ProblemCode = Literal[
    "JOB_STUCK", "COMPLETED_WITH_UNFINISHED_TASK", "OUTPUT_MISSING", "DUB_INCOMPLETE"
]
_DONE = {JobState.completed, JobState.completed_with_warnings}
_ACTIVE = {JobState.queued, JobState.running, JobState.pausing, JobState.cancelling}
_OPEN_TASK = {TaskState.pending, TaskState.ready, TaskState.running, TaskState.retry_wait}
_COUNT_KEYS = ("ready", "review", "failed", "cancelled", "active", "no_job")


@dataclass(frozen=True)
class CourseProblem:
    job_id: str
    code: ProblemCode
    detail: str  # ids and stage names only, never lesson text


@dataclass(frozen=True)
class MediaRow:
    media_id: str
    path: str
    duration_ms: int
    job_id: str | None
    state: str | None
    priority: int | None
    progress: tuple[int, int] | None
    blockers_open: int
    warnings_open: int
    accepted: int
    export_ready: bool
    last_error_code: str | None


@dataclass(frozen=True)
class CourseReport:
    course_id: str
    title: str
    total_duration_ms: int
    rows: list[MediaRow]
    counts: dict[str, int]
    problems: list[CourseProblem]


def list_courses(session: Session) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for c in session.scalars(select(Course).order_by(Course.created_at)).all():
        media_ids = list(session.scalars(select(MediaAsset.id).where(MediaAsset.course_id == c.id)))
        jobs = session.scalar(select(func.count()).select_from(Job).where(
            Job.media_id.in_(media_ids))) or 0  # fmt: skip
        out.append({"id": c.id, "title": c.title, "media": len(media_ids), "jobs": int(jobs)})
    return out


def _newest_job(session: Session, media_id: str) -> Job | None:
    return session.scalar(
        select(Job).where(Job.media_id == media_id).order_by(Job.seq.desc()).limit(1)
    )


def _problems(session: Session, ws: Workspace, job: Job, tasks: list[Task]) -> list[CourseProblem]:
    out: list[CourseProblem] = []
    if job.state in _ACTIVE and not any(t.state in _OPEN_TASK for t in tasks):
        out.append(CourseProblem(job.id, "JOB_STUCK", f"estado {job.state} sem tasks abertas"))
    if job.state in _DONE:
        for t in tasks:
            if t.state != TaskState.succeeded:
                out.append(CourseProblem(job.id, "COMPLETED_WITH_UNFINISHED_TASK",
                                         f"{t.stage}:{t.unit_key} {t.state}"))  # fmt: skip
    for t in tasks:
        if t.state != TaskState.succeeded:
            continue
        outs = session.scalars(select(TaskOutput).where(TaskOutput.task_id == t.id)).all()
        arts = [session.get(Artifact, o.artifact_id) for o in outs]
        if not outs or any(a is None or not artifact_path(ws, a).is_file() for a in arts):
            out.append(CourseProblem(job.id, "OUTPUT_MISSING", f"{t.stage}:{t.unit_key}"))
    if job.state in _DONE and is_dub_mode(job.mode):
        detail = _dub_gap(session, ws, tasks)
        if detail is not None:
            out.append(CourseProblem(job.id, "DUB_INCOMPLETE", detail))
    return out


def _dub_gap(session: Session, ws: Workspace, tasks: list[Task]) -> str | None:
    by_stage = {t.stage: t for t in tasks if t.unit_key == "full"}
    mix, fit, plan = by_stage.get("mix"), by_stage.get("fit"), by_stage.get("plan_utterances")
    if mix is None:
        return None  # an M4 job (dub preview only): nothing more to check
    if mix.state != TaskState.succeeded or task_output(session, ws, mix, "dub_track") is None:
        return "mix sem dub_track"
    if fit is None or plan is None:
        return "sem fit ou plan_utterances"
    fit_path = task_output(session, ws, fit, "fit")
    utt_path = task_output(session, ws, plan, "utterances")
    if fit_path is None or utt_path is None:
        return "documento de fit ou de utterances ausente"
    try:
        fit_ids = {i.id for i in FitDoc.model_validate_json(fit_path.read_bytes()).items}
        utts = UtterancesDoc.model_validate_json(utt_path.read_bytes()).utterances
    except (OSError, ValueError):
        return "documento de fit ou de utterances ilegível"
    missing = [u.id for u in utts if u.id not in fit_ids]
    return f"{len(missing)} utterances fora do fit" if missing else None


def _issue_counts(session: Session, job_id: str) -> tuple[int, int, int]:
    issues = list_issues(session, job_id, status=None)
    blockers = sum(i.status == "open" and i.severity == "blocker" for i in issues)
    warnings = sum(i.status == "open" and i.severity != "blocker" for i in issues)
    return blockers, warnings, sum(i.status == "accepted" for i in issues)


def _export_ready(session: Session, ws: Workspace, job: Job, blockers: int) -> bool:
    if job.state not in _DONE or blockers:
        return False
    if not is_dub_mode(job.mode):
        return True
    mix = next((t for t in job_tasks(session, job.id) if t.stage == "mix"), None)
    return mix is None or dub_track_path(session, ws, job) is not None


def _bucket(row: MediaRow) -> str:
    if row.state is None:
        return "no_job"
    if row.export_ready:
        return "ready"
    if row.state == JobState.failed:
        return "failed"
    if row.state == JobState.cancelled:
        return "cancelled"
    if row.state in (JobState.needs_review, *_DONE):
        return "review"
    return "active"


def course_status(session: Session, ws: Workspace, course_id: str) -> CourseReport:
    course = get_course(session, course_id)
    rows: list[MediaRow] = []
    problems: list[CourseProblem] = []
    for media in course_media(session, course_id):
        rel = relative_path(course, media)
        job = _newest_job(session, media.id)
        if job is None:
            rows.append(MediaRow(media.id, rel, media.duration_ms, None, None, None, None,
                                 0, 0, 0, False, None))  # fmt: skip
            continue
        tasks = job_tasks(session, job.id)
        blockers, warnings, accepted = _issue_counts(session, job.id)
        rows.append(MediaRow(
            media.id, rel, media.duration_ms, job.id, job.state, job.priority,
            (sum(t.state == TaskState.succeeded for t in tasks), len(tasks)),
            blockers, warnings, accepted, _export_ready(session, ws, job, blockers),
            job.last_error_code,
        ))  # fmt: skip
        problems.extend(_problems(session, ws, job, tasks))
    counts: dict[str, int] = dict.fromkeys(_COUNT_KEYS, 0)
    for r in rows:
        counts[_bucket(r)] += 1
    return CourseReport(course.id, course.title, sum(r.duration_ms for r in rows), rows,
                        counts, problems)  # fmt: skip
