"""Workspace garbage collector (spec §8.3, ADR 0008 §5).

Dry-run first: ``plan_gc`` lists what is provably garbage, ``apply_gc`` re-checks every item
right before deleting it. Never touched: exports, voices, models, db, logs, originals, and
anything a task output references (in any job state). When a reference cannot be proven
absent, the file stays. The caller holds the worker lock.
"""

from __future__ import annotations

import json
import logging
import shutil
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.tasks import requeue_corrupt
from babelith.config.settings import ExecutionSettings
from babelith.domain.ids import from_iso
from babelith.domain.states import JobState, TaskState
from babelith.infrastructure.artifacts import artifact_path, verify
from babelith.infrastructure.db.models import Artifact, Job, Task, TaskAttempt, TaskOutput
from babelith.infrastructure.workspace import Workspace, is_reparse_point

log = logging.getLogger("babelith.gc")

GcCategory = Literal["orphan_artifact", "loose_file", "failed_tmp", "cache_entry", "staging"]
CATEGORIES: tuple[GcCategory, ...] = (
    "orphan_artifact", "loose_file", "failed_tmp", "cache_entry", "staging",
)  # fmt: skip
CACHE_KINDS = ("tts", "fit")  # take caches; cache/adapt keys are not recorded in outputs
DOC_TYPES = ("dub_takes", "dub_fit")  # outputs whose items carry ``wav_path``
_FINISHED = {JobState.completed, JobState.completed_with_warnings, JobState.needs_review}
_STOPPED = {JobState.failed, JobState.cancelled}  # reported, never revived (``jobs retry``)


@dataclass(frozen=True)
class GcItem:
    category: GcCategory
    path: Path
    size: int
    artifact_id: str | None = None


@dataclass
class GcPlan:
    items: list[GcItem] = field(default_factory=lambda: [])

    def bytes_by_category(self) -> dict[GcCategory, int]:
        out = dict.fromkeys(CATEGORIES, 0)
        for i in self.items:
            out[i.category] += i.size
        return out

    def count_by_category(self) -> dict[GcCategory, int]:
        out = dict.fromkeys(CATEGORIES, 0)
        for i in self.items:
            out[i.category] += 1
        return out


@dataclass
class GcResult:
    removed: int = 0
    freed_bytes: int = 0
    errors: list[tuple[str, str]] = field(default_factory=lambda: [])


@dataclass
class VerifyReport:
    checked: int = 0
    bad: list[str] = field(default_factory=lambda: [])


# ---------------------------------------------------------------------------- helpers
def _mtime(p: Path) -> float | None:
    try:
        return p.stat().st_mtime
    except OSError:
        return None


def _old(p: Path, now: datetime, hours: float) -> bool:
    m = _mtime(p)
    return m is not None and m <= now.timestamp() - hours * 3600


def _files(root: Path) -> Iterator[Path]:
    """Regular files under ``root``, never following links/reparse points."""
    if not root.is_dir() or is_reparse_point(root):
        return
    for p in sorted(root.iterdir()):
        if is_reparse_point(p):
            continue
        if p.is_dir():
            yield from _files(p)
        elif p.is_file():
            yield p


def _size(p: Path) -> int:
    if p.is_dir():
        return sum(_size(f) for f in _files(p))
    try:
        return p.stat().st_size
    except OSError:
        return 0


def _referenced_artifact_ids(session: Session) -> set[str]:
    return set(session.scalars(select(TaskOutput.artifact_id).distinct()))


def _live_cache_keys(session: Session, ws: Workspace) -> set[str] | None:
    """Keys (file stems) of the takes referenced by any task output; ``None`` if any doc
    cannot be read: then nothing in the cache is provably garbage."""
    keys: set[str] = set()
    arts = session.scalars(
        select(Artifact)
        .join(TaskOutput, TaskOutput.artifact_id == Artifact.id)
        .where(Artifact.type.in_(DOC_TYPES))
        .distinct()
    ).all()
    for art in arts:
        try:
            doc = json.loads(artifact_path(ws, art).read_text("utf-8"))
            items = doc["takes"] if art.type == "dub_takes" else doc["items"]
            keys.update(Path(str(i["wav_path"])).stem for i in items if i.get("wav_path"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            log.warning("gc: cache preservado, documento ilegível",
                        extra={"artifact": art.id, "err": type(e).__name__})  # fmt: skip
            return None
    return keys


# ---------------------------------------------------------------------------- plan
def plan_gc(session: Session, ws: Workspace, settings: ExecutionSettings, now: datetime) -> GcPlan:
    safety = settings.gc_safety_hours
    items: list[GcItem] = []
    referenced = _referenced_artifact_ids(session)
    known: set[str] = set()
    for art in session.scalars(select(Artifact)).all():
        known.add(art.relative_path)
        if art.id in referenced:
            continue
        p = artifact_path(ws, art)
        aged = _old(p, now, safety) if p.exists() else (
            from_iso(art.created_at).timestamp() <= now.timestamp() - safety * 3600)  # fmt: skip
        if aged:
            items.append(GcItem("orphan_artifact", p, _size(p), art.id))
    root = ws.artifacts_dir
    for p in _files(root / "sha256"):
        if p.relative_to(root).as_posix() not in known and _old(p, now, safety):
            items.append(GcItem("loose_file", p, _size(p)))
    items.extend(_plan_tmp(session, ws, settings, now))
    keys = _live_cache_keys(session, ws)
    for kind in CACHE_KINDS:
        base = ws.cache_dir / kind
        for p in _files(base):
            if p.parent.name == "staging":
                if _old(p, now, safety):
                    items.append(GcItem("staging", p, _size(p)))
            elif keys is not None and p.stem not in keys and _old(p, now, safety):
                items.append(GcItem("cache_entry", p, _size(p)))
    return GcPlan(items)


def _plan_tmp(
    session: Session, ws: Workspace, settings: ExecutionSettings, now: datetime
) -> list[GcItem]:
    """``tmp/<job>/<task>/<attempt>`` of attempts that are not running, past the retention."""
    hours = max(settings.failed_tmp_retention_days * 24, settings.gc_safety_hours)
    out: list[GcItem] = []
    if not ws.tmp_dir.is_dir():
        return out
    for job_dir in sorted(ws.tmp_dir.iterdir()):
        if not job_dir.is_dir() or is_reparse_point(job_dir):
            continue
        for task_dir in sorted(p for p in job_dir.iterdir() if p.is_dir()):
            if is_reparse_point(task_dir):
                continue
            for att_dir in sorted(p for p in task_dir.iterdir() if p.is_dir()):
                if is_reparse_point(att_dir) or not _attempt_dir_collectable(session, att_dir):
                    continue
                if _old(att_dir, now, hours):
                    out.append(GcItem("failed_tmp", att_dir, _size(att_dir)))
    return out


def _attempt_dir_collectable(session: Session, att_dir: Path) -> bool:
    att = session.get(TaskAttempt, att_dir.name)
    return att is None or att.status != "running"


# ---------------------------------------------------------------------------- apply
def _still_garbage(
    session: Session, item: GcItem, keys: set[str] | None, known: set[str], ws: Workspace
) -> bool:
    match item.category:
        case "orphan_artifact":
            ref = session.scalar(
                select(TaskOutput.task_id).where(TaskOutput.artifact_id == item.artifact_id)
            )
            return ref is None
        case "loose_file":
            return item.path.relative_to(ws.artifacts_dir).as_posix() not in known
        case "failed_tmp":
            return _attempt_dir_collectable(session, item.path)
        case "cache_entry":
            return keys is not None and item.path.stem not in keys
        case "staging":
            return True


def apply_gc(
    session: Session, ws: Workspace, plan: GcPlan, settings: ExecutionSettings, now: datetime
) -> GcResult:
    """Delete the planned items that are still garbage; an error on one never stops the rest."""
    del settings, now  # the plan already applied the windows
    result = GcResult()
    keys = _live_cache_keys(session, ws)
    known = set(session.scalars(select(Artifact.relative_path)))
    for item in plan.items:
        if not _still_garbage(session, item, keys, known, ws):
            continue
        try:
            if item.path.is_dir():
                shutil.rmtree(item.path)
            else:
                item.path.unlink(missing_ok=True)
        except OSError as e:
            result.errors.append((str(item.path), type(e).__name__))
            continue
        if item.artifact_id is not None:
            art = session.get(Artifact, item.artifact_id)
            if art is not None:
                session.delete(art)
                session.flush()
        result.removed += 1
        result.freed_bytes += item.size
        log.info("gc: removido", extra={"category": item.category, "bytes": item.size})
    for base in (ws.artifacts_dir, ws.cache_dir, ws.tmp_dir):
        _prune_empty_dirs(base)
    return result


def _prune_empty_dirs(base: Path) -> None:
    if not base.is_dir():
        return
    for d in sorted((p for p in base.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        try:
            d.rmdir()  # only succeeds when empty
        except OSError:
            continue


# ---------------------------------------------------------------------------- verify
def verify_all(session: Session, ws: Workspace, *, requeue: bool) -> VerifyReport:
    """Hash every referenced artifact. With ``requeue``, redo the tasks that own a bad one,
    except in failed or cancelled jobs: those stay as the user left them."""
    rep = VerifyReport()
    arts = session.scalars(
        select(Artifact).join(TaskOutput, TaskOutput.artifact_id == Artifact.id).distinct()
    ).all()
    for art in sorted(arts, key=lambda a: a.id):
        rep.checked += 1
        if verify(session, ws, art):
            continue
        rep.bad.append(art.id)
        if not requeue:
            continue
        owners = session.scalars(
            select(Task)
            .join(TaskOutput, TaskOutput.task_id == Task.id)
            .where(TaskOutput.artifact_id == art.id, Task.state == TaskState.succeeded)
        ).all()
        for task in owners:
            job = session.get(Job, task.job_id)
            if job is None or job.state in _STOPPED:
                continue
            requeue_corrupt(session, task, 1, finished=job.state in _FINISHED)
    session.flush()
    return rep
