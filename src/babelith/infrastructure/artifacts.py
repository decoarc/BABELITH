"""Content-addressed, immutable artifact store (spec §8.2 step 4, §9)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import new_id, utcnow_iso
from babelith.infrastructure.db.models import Artifact, TaskOutput
from babelith.infrastructure.workspace import Workspace
from babelith.util.hashing import sha256_file


def _rel(sha: str, ext: str) -> str:
    return f"sha256/{sha[:2]}/{sha}.{ext}"


def artifact_path(ws: Workspace, art: Artifact) -> Path:
    return ws.artifacts_dir / art.relative_path


def _fsync_file(p: Path) -> None:
    with p.open("rb+") as f:
        os.fsync(f.fileno())


def _fsync_dir(d: Path) -> None:
    if os.name == "nt":  # directories cannot be opened for fsync on Windows
        return
    fd = os.open(d, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def promote(
    session: Session,
    ws: Workspace,
    src: Path,
    type: str,  # noqa: A002 - spec field name
    ext: str,
    schema_version: int | None = None,
    metadata: dict[str, Any] | None = None,
) -> Artifact:
    """Move ``src`` into the store under its SHA-256; idempotent per content."""
    if src.name.endswith(".partial") or not src.is_file():
        raise BabelithError(ErrorCode.INVALID_OUTPUT, f"saída ausente ou parcial: {src.name}")
    ext = ext.lstrip(".").lower()
    _fsync_file(src)
    sha = sha256_file(src)
    size = src.stat().st_size
    existing = session.scalar(select(Artifact).where(Artifact.sha256 == sha))
    rel = existing.relative_path if existing is not None else _rel(sha, ext)
    dst = ws.artifacts_dir / rel
    if dst.is_file() and sha256_file(dst) == sha:
        src.unlink()
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dst)
        _fsync_dir(dst.parent)
    if existing is not None:
        existing.integrity_status = "ok"
        session.flush()
        return existing
    art = Artifact(
        id=new_id("art"), type=type, sha256=sha, relative_path=rel, size=size, ext=ext,
        schema_version=schema_version, metadata_json=json.dumps(metadata or {}, ensure_ascii=False),
        created_at=utcnow_iso(), integrity_status="ok",
    )  # fmt: skip
    session.add(art)
    session.flush()
    return art


def verify(session: Session, ws: Workspace, art: Artifact) -> bool:
    p = artifact_path(ws, art)
    if not p.is_file():
        art.integrity_status = "missing"
    else:
        art.integrity_status = "ok" if sha256_file(p) == art.sha256 else "corrupt"
    session.flush()
    return art.integrity_status == "ok"


def record_output(session: Session, task_id: str, role: str, art: Artifact, idx: int = 0) -> bool:
    """Link ``art`` as a task output. Re-linking the same artifact is a no-op (False)."""
    cur = session.get(TaskOutput, (task_id, role, idx))
    if cur is not None:
        if cur.artifact_id == art.id:
            return False
        raise BabelithError(
            ErrorCode.INVALID_OUTPUT,
            f"task {task_id} já tem outro artefato no papel {role}[{idx}]",
        )
    session.add(TaskOutput(task_id=task_id, role=role, idx=idx, artifact_id=art.id))
    session.flush()
    return True
