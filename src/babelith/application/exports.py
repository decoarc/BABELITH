"""Readable exports (ADR 0004 §10, ADR 0005 §6): copies of artifacts into
``<workspace>/exports``.

Never next to the original media, never over an existing file.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.issues import list_issues
from babelith.application.jobs import JobConflict, get_job, job_tasks
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import Artifact, Course, MediaAsset, Task, TaskOutput
from babelith.infrastructure.workspace import Workspace, safe_join

SUPPORTED_FORMATS = ("srt", "vtt", "all")
_NON_SLUG = re.compile(r"[^a-z0-9]+")
_ROLES = {
    "srt": (("subs_source_srt", "source", "srt"), ("subs_target_srt", "target", "srt")),
    "vtt": (("subs_source_vtt", "source", "vtt"), ("subs_target_vtt", "target", "vtt")),
}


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


def write_group(directory: Path, stem: str, items: list[tuple[str, bytes]]) -> list[Path]:
    """Create every ``<stem>[-N]<suffix>`` with the same, smallest free N; never overwrites
    (exclusive create)."""
    directory.mkdir(parents=True, exist_ok=True)
    for n in range(1, 1000):
        base = stem if n == 1 else f"{stem}-{n}"
        paths = [directory / f"{base}{suffix}" for suffix, _ in items]
        if any(p.exists() for p in paths):
            continue
        written: list[Path] = []
        try:
            for path, (_, data) in zip(paths, items, strict=True):
                with path.open("xb") as f:
                    f.write(data)
                written.append(path)
        except FileExistsError:  # created meanwhile by someone else: try the next N
            continue
        return written
    raise BabelithError(ErrorCode.INVALID_INPUT, f"exports demais com o nome {stem} em {directory}")


def export_job(session: Session, ws: Workspace, job_id: str, fmt: str = "all") -> list[Path]:
    """Copy the job's subtitle sidecars (original and target, SRT and/or VTT) into
    ``exports/<curso>/<mídia>/<locale de destino>/r<rev>/``."""
    if fmt not in SUPPORTED_FORMATS:
        raise BabelithError(
            ErrorCode.INVALID_INPUT, f"formato não suportado: {fmt} (use srt, vtt ou all)"
        )
    job = get_job(session, job_id)
    subs = next((t for t in job_tasks(session, job.id) if t.stage == "build_subtitles"), None)
    if subs is None or subs.state != "succeeded":
        raise JobConflict("legendas ainda não concluídas: rode o worker e tente de novo")
    report_path = task_output(session, ws, subs, "subtitles_report")
    roles = [r for f in (("srt", "vtt") if fmt == "all" else (fmt,)) for r in _ROLES[f]]
    try:
        if report_path is None:
            raise OSError("relatório ausente")
        report = json.loads(report_path.read_text("utf-8"))
        locales = {"source": str(report["source_locale"]), "target": str(report["target_locale"])}
        items: list[tuple[str, bytes]] = []
        for role, side, ext in roles:
            path = task_output(session, ws, subs, role)
            if path is None:
                raise OSError(f"saída {role} ausente")
            tag = locales[side]
            if side == "source" and locales["source"] == locales["target"]:
                tag = f"{tag}.source"
            items.append((f".{tag}.{ext}", path.read_bytes()))
    except (OSError, ValueError, KeyError) as e:
        msg = f"legendas ilegíveis: {type(e).__name__}"
        raise BabelithError(ErrorCode.INVALID_OUTPUT, msg) from None
    media = session.get(MediaAsset, job.media_id)
    assert media is not None
    course = session.get(Course, media.course_id) if media.course_id else None
    stem = slugify(Path(media.canonical_path).stem, media.id)
    directory = safe_join(
        ws.exports_dir,
        slugify(course.title, course.id) if course is not None else "sem-curso",
        stem, slugify(locales["target"], "und"), f"r{job.revision}",
    )  # fmt: skip
    return write_group(directory, stem, items)


def missing_units(session: Session, job_id: str) -> int:
    """Open TRANSLATION_MISSING issues of the job (units left out of the target subtitles)."""
    return sum(1 for i in list_issues(session, job_id) if i.code == "TRANSLATION_MISSING")
