"""Readable exports (ADR 0004 §10): copies of artifacts into ``<workspace>/exports``.

Never next to the original media, never over an existing file.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.jobs import JobConflict, get_job, job_tasks
from babelith.asr.errors import validation_summary
from babelith.asr.transcript import TranscriptDoc
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import Artifact, Course, MediaAsset, Task, TaskOutput
from babelith.infrastructure.workspace import Workspace, safe_join

SUPPORTED_FORMATS = ("srt",)
_NON_SLUG = re.compile(r"[^a-z0-9]+")


def slugify(text: str, fallback: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = _NON_SLUG.sub("-", ascii_text.lower()).strip("-")[:60].strip("-")
    return slug or fallback


def task_output(session: Session, ws: Workspace, task: Task, role: str) -> Path | None:
    out = session.scalar(
        select(TaskOutput).where(TaskOutput.task_id == task.id, TaskOutput.role == role)
    )
    art = session.get(Artifact, out.artifact_id) if out is not None else None
    return artifact_path(ws, art) if art is not None else None


def _merge_task(session: Session, job_id: str) -> Task | None:
    return next((t for t in job_tasks(session, job_id) if t.stage == "merge_transcript"), None)


def _write_new(directory: Path, stem: str, suffix: str, data: bytes) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for n in range(1, 1000):
        path = directory / (f"{stem}{suffix}" if n == 1 else f"{stem}-{n}{suffix}")
        try:
            with path.open("xb") as f:  # exclusive create: never overwrites
                f.write(data)
            return path
        except FileExistsError:
            continue
    raise BabelithError(ErrorCode.INVALID_INPUT, f"exports demais com o nome {stem} em {directory}")


def export_job(session: Session, ws: Workspace, job_id: str, fmt: str) -> Path:
    if fmt not in SUPPORTED_FORMATS:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"formato não suportado no M2: {fmt}")
    job = get_job(session, job_id)
    merge = _merge_task(session, job.id)
    srt = task_output(session, ws, merge, "srt_source") if merge is not None else None
    doc_path = task_output(session, ws, merge, "transcript") if merge is not None else None
    if merge is None or merge.state != "succeeded" or srt is None or doc_path is None:
        raise JobConflict("transcrição ainda não concluída: rode o worker e tente de novo")
    try:
        locale = TranscriptDoc.model_validate_json(doc_path.read_text("utf-8")).locale
        data = srt.read_bytes()
    except ValidationError as e:
        msg = f"transcrição ilegível: {validation_summary(e)}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    except (OSError, ValueError) as e:
        msg = f"transcrição ilegível: {type(e).__name__}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    media = session.get(MediaAsset, job.media_id)
    assert media is not None
    course = session.get(Course, media.course_id) if media.course_id else None
    stem = slugify(Path(media.canonical_path).stem, media.id)
    directory = safe_join(
        ws.exports_dir,
        slugify(course.title, course.id) if course is not None else "sem-curso",
        stem, slugify(locale, "und"), f"r{job.revision}",
    )  # fmt: skip
    return _write_new(directory, stem, f".{locale}.srt", data)
