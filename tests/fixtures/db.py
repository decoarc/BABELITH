"""Workspace + migrated database fixtures shared by integration tests."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from babelith.domain.ids import new_id, utcnow_iso
from babelith.infrastructure.db.engine import make_engine, upgrade
from babelith.infrastructure.db.models import Job, MediaAsset, Task
from babelith.infrastructure.workspace import Workspace


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return Workspace.open(tmp_path / "ws 明 ação")


@pytest.fixture
def db_engine(ws: Workspace) -> Iterator[Engine]:
    upgrade(ws.db_path)
    eng = make_engine(ws.db_path)
    yield eng
    eng.dispose()


@pytest.fixture
def db_session(db_engine: Engine) -> Iterator[Session]:
    s = Session(db_engine, expire_on_commit=False)
    yield s
    s.rollback()
    s.close()


def make_media(session: Session, sha: str = "0" * 64, path: str = "C:/aula 明.mp4") -> MediaAsset:
    m = MediaAsset(
        id=new_id("med"), course_id=None, canonical_path=path, sha256=sha, size=1, mtime_ns=1,
        probe_json="{}", duration_ms=3000, audio_stream_index=1, created_at=utcnow_iso(),
    )  # fmt: skip
    session.add(m)
    session.flush()
    return m


def make_job(session: Session, media_id: str) -> Job:
    now = utcnow_iso()
    j = Job(
        id=new_id("job"), media_id=media_id, mode="subtitles", source_locale="auto",
        target_locale="pt-BR", profile_name="fake", profile_snapshot_json="{}", config_hash="h",
        revision=1, parent_job_id=None, state="queued", desired_state="active",
        idempotency_key=None, request_hash="r", progress_done=0, progress_total=0,
        last_error_code=None, last_error=None, created_at=now, updated_at=now,
    )  # fmt: skip
    session.add(j)
    session.flush()
    return j


def make_task(session: Session, job_id: str, stage: str = "asr", state: str = "ready") -> Task:
    now = utcnow_iso()
    t = Task(
        id=new_id("tsk"), job_id=job_id, stage=stage, engine_id="fake_asr", unit_key="full",
        fingerprint=None, state=state, attempt_count=0, interrupted_count=0, max_attempts=3,
        priority=0, available_at=now, last_error_code=None, last_error=None,
        created_at=now, updated_at=now,
    )  # fmt: skip
    session.add(t)
    session.flush()
    return t


@pytest.fixture
def task(db_session: Session) -> Task:
    m = make_media(db_session)
    j = make_job(db_session, m.id)
    return make_task(db_session, j.id)
