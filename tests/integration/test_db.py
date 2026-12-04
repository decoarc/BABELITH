from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from babelith.domain.ids import new_id, utcnow_iso
from babelith.infrastructure.db.engine import downgrade, make_engine, session_scope, upgrade
from babelith.infrastructure.db.models import Base, FitBudget, Job, MediaAsset, Task


def _media(session_id: str = "med_x") -> MediaAsset:
    return MediaAsset(
        id=session_id, course_id=None, canonical_path="C:/a 明.mp4", sha256="0" * 64, size=1,
        mtime_ns=1, probe_json="{}", duration_ms=1000, audio_stream_index=1,
        created_at=utcnow_iso(),
    )  # fmt: skip


def _job(media_id: str, key: str | None = None) -> Job:
    now = utcnow_iso()
    return Job(
        id=new_id("job"), media_id=media_id, mode="subtitles", source_locale="auto",
        target_locale="pt-BR", profile_name="fake", profile_snapshot_json="{}", config_hash="h",
        revision=1, parent_job_id=None, state="queued", desired_state="active",
        idempotency_key=key, request_hash="r", progress_done=0, progress_total=0,
        last_error_code=None, last_error=None, created_at=now, updated_at=now,
    )  # fmt: skip


def _task(job_id: str, stage: str = "asr") -> Task:
    now = utcnow_iso()
    return Task(
        id=new_id("tsk"), job_id=job_id, stage=stage, engine_id="fake_asr", unit_key="full",
        fingerprint=None, state="pending", attempt_count=0, interrupted_count=0, max_attempts=3,
        priority=0, available_at=now, last_error_code=None, last_error=None,
        created_at=now, updated_at=now,
    )  # fmt: skip


def test_upgrade_creates_schema_and_pragmas(tmp_path: Path) -> None:
    db = tmp_path / "db 明.sqlite3"
    upgrade(db)
    eng = make_engine(db)
    with eng.connect() as c:
        assert c.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
        assert c.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert c.exec_driver_sql("PRAGMA busy_timeout").scalar() == 5000
        names = set(inspect(c).get_table_names())
    assert {"course", "media_asset", "job", "task", "task_dependency", "task_attempt",
            "artifact", "task_output", "job_event"} <= names  # fmt: skip
    eng.dispose()


def test_foreign_keys_enforced(tmp_path: Path) -> None:
    db = tmp_path / "x.sqlite3"
    upgrade(db)
    eng = make_engine(db)
    with pytest.raises(IntegrityError), session_scope(eng) as s:
        s.add(_task("job_missing"))
    eng.dispose()


def test_task_identity_unique(tmp_path: Path) -> None:
    db = tmp_path / "x.sqlite3"
    upgrade(db)
    eng = make_engine(db)
    with session_scope(eng) as s:
        s.add(_media())
        s.flush()
        j = _job("med_x")
        s.add(j)
        s.flush()
        s.add(_task(j.id))
        jid = j.id
    with pytest.raises(IntegrityError), session_scope(eng) as s:
        s.add(_task(jid))
    eng.dispose()


def test_job_idempotency_key_unique(tmp_path: Path) -> None:
    db = tmp_path / "x.sqlite3"
    upgrade(db)
    eng = make_engine(db)
    with session_scope(eng) as s:
        s.add(_media())
        s.flush()
        s.add(_job("med_x", "k1"))
    with pytest.raises(IntegrityError), session_scope(eng) as s:
        s.add(_job("med_x", "k1"))
    eng.dispose()


def test_downgrade_to_base_and_back(tmp_path: Path) -> None:
    db = tmp_path / "x.sqlite3"
    upgrade(db)
    downgrade(db, "base")
    eng = make_engine(db)
    with eng.connect() as c:
        assert "job" not in inspect(c).get_table_names()
    eng.dispose()
    upgrade(db)


def test_models_match_migration(tmp_path: Path) -> None:
    db = tmp_path / "x.sqlite3"
    upgrade(db)
    eng = make_engine(db)
    with eng.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    eng.dispose()
    assert diff == []


def test_transactions_take_the_write_lock_up_front(tmp_path: Path) -> None:
    """Read-then-write in one session must not interleave with another writer (lost update)."""
    import sqlite3

    db = tmp_path / "x.sqlite3"
    upgrade(db)
    eng = make_engine(db)
    with session_scope(eng) as s:
        s.add(_media())
    with session_scope(eng) as s:
        s.get(MediaAsset, "med_x")  # só leitura até aqui
        other = sqlite3.connect(db, timeout=0.2)
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            other.execute("UPDATE media_asset SET size = 2")
            other.commit()
        other.close()
    eng.dispose()


def test_downgrade_0002_to_0001_drops_new_tables(tmp_path: Path) -> None:
    db = tmp_path / "x.sqlite3"
    upgrade(db)
    eng = make_engine(db)
    with eng.connect() as c:
        assert {"chunk", "review_issue"} <= set(inspect(c).get_table_names())
    eng.dispose()
    downgrade(db, "0001")
    eng = make_engine(db)
    with eng.connect() as c:
        names = set(inspect(c).get_table_names())
    eng.dispose()
    assert "chunk" not in names and "review_issue" not in names and "job" in names


def test_unit_edit_table_upgrade_and_downgrade(tmp_path: Path) -> None:
    db = tmp_path / "e.sqlite3"
    upgrade(db)
    eng = make_engine(db)
    with eng.connect() as c:
        assert "unit_edit" in set(inspect(c).get_table_names())
    eng.dispose()
    downgrade(db, "0002")
    eng = make_engine(db)
    with eng.connect() as c:
        names = set(inspect(c).get_table_names())
    eng.dispose()
    assert "unit_edit" not in names and "review_issue" in names


def test_migration_0004_fit_budget(tmp_path: Path) -> None:
    db = tmp_path / "f.sqlite3"
    upgrade(db)
    eng = make_engine(db)
    with eng.connect() as c:
        assert "fit_budget" in set(inspect(c).get_table_names())
    eng.dispose()
    downgrade(db, "0003")
    eng = make_engine(db)
    with eng.connect() as c:
        assert "fit_budget" not in set(inspect(c).get_table_names())
    eng.dispose()
    upgrade(db)
    eng = make_engine(db)
    with session_scope(eng) as s:
        s.add(_media())
        s.flush()
        job = _job("med_x")
        s.add(job)
        s.flush()
        s.add(FitBudget(job_id=job.id, unit_id="u1", round=1, budget_ms=900,
                        created_at=utcnow_iso()))  # fmt: skip
    with pytest.raises(IntegrityError), session_scope(eng) as s:
        s.add(FitBudget(job_id=job.id, unit_id="u1", round=2, budget_ms=800,
                        created_at=utcnow_iso()))  # fmt: skip
    eng.dispose()


def test_migration_0005_backfills_seq_in_creation_order(tmp_path: Path) -> None:
    import sqlite3

    db = tmp_path / "s.sqlite3"
    upgrade(db, "0004")
    con = sqlite3.connect(db)
    con.execute(
        "INSERT INTO media_asset VALUES ('med_x', NULL, 'C:/a.mp4', ?, 1, 1, '{}', 1000, 1, 't')",
        ("0" * 64,),
    )
    for jid, created in (("job_c", "2026-01-03"), ("job_a", "2026-01-01"), ("job_b", "2026-01-02")):
        con.execute(
            "INSERT INTO job (id, media_id, mode, source_locale, target_locale, profile_name,"
            " profile_snapshot_json, config_hash, revision, state, desired_state, request_hash,"
            " progress_done, progress_total, created_at, updated_at) VALUES"
            " (?, 'med_x', 'subtitles', 'auto', 'pt-BR', 'fake', '{}', 'h', 1, 'queued',"
            " 'active', 'r', 0, 0, ?, ?)",
            (jid, created, created),
        )
    con.commit()
    con.close()
    upgrade(db)
    con = sqlite3.connect(db)
    rows = con.execute("SELECT id, seq, priority FROM job ORDER BY seq").fetchall()
    con.close()
    assert rows == [("job_a", 1, 0), ("job_b", 2, 0), ("job_c", 3, 0)]
    downgrade(db, "0004")
    upgrade(db)


def test_seq_is_assigned_in_insert_order_within_one_flush(tmp_path: Path) -> None:
    db = tmp_path / "q.sqlite3"
    upgrade(db)
    eng = make_engine(db)
    with session_scope(eng) as s:
        s.add(_media())
        s.flush()
        jobs = [_job("med_x") for _ in range(5)]
        for j in jobs:
            j.created_at = "2026-01-01T00:00:00.000Z"  # same millisecond
            s.add(j)
        s.flush()
        assert [j.seq for j in jobs] == [1, 2, 3, 4, 5]
        assert all(j.priority == 0 for j in jobs)
        later = _job("med_x")
        s.add(later)
        s.flush()
        assert later.seq == 6
    eng.dispose()
