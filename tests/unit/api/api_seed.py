"""Rows for API tests, written through the state's own engine."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from babelith.domain.ids import new_id, utcnow_iso
from babelith.infrastructure.db.models import Course, Job, JobEvent, MediaAsset, ReviewIssue, Task

PROBE = {
    "streams": [
        {"index": 0, "codec_type": "video", "codec_name": "h264"},
        {"index": 1, "codec_type": "audio", "codec_name": "aac", "channels": 2,
         "tags": {"language": "eng"}},
    ]
}  # fmt: skip


def course(
    s: Session, title: str = "curso pintura 明 🎨", root: str = "D:/cursos/pintura"
) -> Course:
    c = Course(id=new_id("crs"), title=title, source_root=root, created_at=utcnow_iso())
    s.add(c)
    s.flush()
    return c


def media(s: Session, course_id: str | None = None, path: str = "D:/cursos/pintura/01 aula.mp4",
          duration_ms: int = 3_600_000) -> MediaAsset:  # fmt: skip
    m = MediaAsset(
        id=new_id("med"), course_id=course_id, canonical_path=path, sha256=new_id("sha"),
        size=123, mtime_ns=1, probe_json=json.dumps(PROBE), duration_ms=duration_ms,
        audio_stream_index=1, created_at=utcnow_iso(),
    )  # fmt: skip
    s.add(m)
    s.flush()
    return m


_SEQ = [0]


def job(s: Session, media_id: str, state: str = "queued", **kw: Any) -> Job:
    now = utcnow_iso()
    _SEQ[0] += 1
    j = Job(
        id=new_id("job"), media_id=media_id, mode=kw.get("mode", "subtitles"),
        source_locale="en", target_locale="pt-BR", profile_name="fake",
        profile_snapshot_json="{}", config_hash="h", revision=1, parent_job_id=None,
        state=state, desired_state=kw.get("desired_state", "active"), idempotency_key=None,
        request_hash=new_id("r"), priority=kw.get("priority", 0), seq=_SEQ[0],
        progress_done=0, progress_total=0, last_error_code=None, last_error=None,
        created_at=now, updated_at=now,
    )  # fmt: skip
    s.add(j)
    s.flush()
    return j


def task(s: Session, job_id: str, stage: str, state: str = "ready", unit: str = "full") -> Task:
    now = utcnow_iso()
    t = Task(
        id=new_id("tsk"), job_id=job_id, stage=stage, engine_id="fake", unit_key=unit,
        fingerprint=None, state=state, attempt_count=0, interrupted_count=0, max_attempts=3,
        priority=0, available_at=now, last_error_code=None, last_error=None,
        created_at=now, updated_at=now,
    )  # fmt: skip
    s.add(t)
    s.flush()
    return t


def issue(s: Session, job_id: str, severity: str = "blocker", status: str = "open") -> ReviewIssue:
    now = utcnow_iso()
    i = ReviewIssue(
        id=new_id("iss"), job_id=job_id, unit_key=new_id("fit"), code="DUB_OVER_WINDOW",
        severity=severity, message="fala longa", excerpt=None, start_ms=0, end_ms=1000,
        status=status, resolution=None, created_at=now, updated_at=now,
    )  # fmt: skip
    s.add(i)
    s.flush()
    return i


def event(s: Session, job_id: str, event_type: str = "task_succeeded",
          payload: dict[str, Any] | None = None) -> JobEvent:  # fmt: skip
    e = JobEvent(job_id=job_id, task_id=None, event_type=event_type,
                 payload_json=json.dumps(payload or {}), created_at=utcnow_iso())  # fmt: skip
    s.add(e)
    s.flush()
    return e
