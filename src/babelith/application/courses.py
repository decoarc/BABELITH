"""Course-level operations (ADR 0008 §2, §7): batch job creation and the course report."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path, PurePath
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.jobs import (
    JobRequest,
    create_job,
    normalized_request,
    request_hash,
)
from babelith.config.settings import Settings
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.engines.contracts import EngineDescriptor
from babelith.infrastructure.db.models import Course, MediaAsset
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
