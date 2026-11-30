"""Media discovery and import (spec §5.1): probe, stream selection, streaming SHA-256."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.domain.errors import ErrorCode
from babelith.domain.ids import new_id, utcnow_iso
from babelith.infrastructure.db.models import Course, MediaAsset
from babelith.infrastructure.workspace import is_reparse_point
from babelith.media.ffprobe import FFmpegError, NoAudioStream, probe, select_audio_stream
from babelith.util.hashing import sha256_file

MEDIA_EXTENSIONS = frozenset({".mp4", ".mkv", ".mov", ".avi", ".webm"})


@dataclass
class ImportItem:
    path: Path
    status: Literal["imported", "existing", "failed"]
    media_id: str | None = None
    error_code: ErrorCode | None = None
    message: str | None = None


@dataclass
class ImportReport:
    items: list[ImportItem] = field(default_factory=lambda: [])
    course_id: str | None = None


def _is_media(p: Path) -> bool:
    return p.suffix.lower() in MEDIA_EXTENSIONS


def discover(root: Path, recursive: bool) -> list[Path]:
    """Media files under ``root`` (or ``root`` itself), never following links/reparse points."""
    if root.is_file():
        return [root] if _is_media(root) and not is_reparse_point(root) else []
    found: list[Path] = []
    stack = [root]
    while stack:
        d = stack.pop()
        with os.scandir(d) as it:
            for entry in it:
                p = Path(entry.path)
                if is_reparse_point(p):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if recursive:
                        stack.append(p)
                elif entry.is_file(follow_symlinks=False) and _is_media(p):
                    found.append(p)
    return sorted(found, key=lambda p: str(p).casefold())


def _import_one(session: Session, path: Path, course_id: str | None, dry_run: bool) -> ImportItem:
    canonical = path.resolve()
    try:
        pr = probe(canonical)
        stream = select_audio_stream(pr)
    except NoAudioStream as e:
        return ImportItem(path, "failed", error_code=ErrorCode.NO_AUDIO_STREAM, message=str(e))
    except FFmpegError as e:
        return ImportItem(
            path, "failed", error_code=ErrorCode.INVALID_INPUT, message=str(e).splitlines()[0]
        )
    sha = sha256_file(canonical)
    existing = session.scalar(
        select(MediaAsset).where(
            MediaAsset.canonical_path == str(canonical), MediaAsset.sha256 == sha
        )
    )
    if existing is not None:
        return ImportItem(path, "existing", media_id=existing.id)
    if dry_run:
        return ImportItem(path, "imported")
    st = canonical.stat()
    media = MediaAsset(
        id=new_id("med"), course_id=course_id, canonical_path=str(canonical), sha256=sha,
        size=st.st_size, mtime_ns=st.st_mtime_ns, probe_json=json.dumps(pr.raw, ensure_ascii=False),
        duration_ms=pr.duration_ms, audio_stream_index=stream.index, created_at=utcnow_iso(),
    )  # fmt: skip
    session.add(media)
    session.flush()
    return ImportItem(path, "imported", media_id=media.id)


def import_media(
    session: Session, root: Path, recursive: bool, dry_run: bool = False
) -> ImportReport:
    report = ImportReport()
    if root.is_dir() and not dry_run:
        canonical_root = str(root.resolve())
        course = session.scalar(select(Course).where(Course.source_root == canonical_root))
        if course is None:
            course = Course(
                id=new_id("crs"), title=root.name, source_root=canonical_root,
                created_at=utcnow_iso(),
            )  # fmt: skip
            session.add(course)
            session.flush()
        report.course_id = course.id
    for p in discover(root, recursive):
        report.items.append(_import_one(session, p, report.course_id, dry_run))
    return report
