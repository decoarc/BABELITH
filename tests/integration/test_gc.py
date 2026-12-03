"""Garbage collector (ADR 0008 §5): dry-run plan, re-checked apply, full verification."""

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fixtures.db import make_job, make_media, make_task
from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.gc import apply_gc, plan_gc, verify_all
from babelith.config.settings import ExecutionSettings
from babelith.domain.ids import new_id, utcnow_iso
from babelith.infrastructure.artifacts import artifact_path, promote, record_output
from babelith.infrastructure.db.models import Artifact, Task, TaskAttempt
from babelith.infrastructure.workspace import Workspace

EXE = ExecutionSettings()
NOW = datetime.now(UTC)
OLD = time.time() - 30 * 24 * 3600  # older than every window


def age(*paths: Path) -> None:
    for p in paths:
        os.utime(p, (OLD, OLD))


def write(p: Path, data: bytes = b"x") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def make_artifact(s: Session, ws: Workspace, data: bytes, typ: str = "blob", ext: str = "bin",
                  task: Task | None = None, role: str = "out") -> Artifact:  # fmt: skip
    art = promote(s, ws, write(ws.tmp_dir / "staging-test" / new_id("f"), data), typ, ext)
    if task is not None:
        record_output(s, task.id, role, art)
    age(artifact_path(ws, art))
    return art


def cache_entry(ws: Workspace, kind: str, key: str) -> Path:
    wav = write(ws.cache_dir / kind / key[:2] / f"{key}.wav", b"RIFF")
    meta = write(ws.cache_dir / kind / key[:2] / f"{key}.json", b"{}")
    age(wav, meta)
    return wav


def takes_doc(wav: Path) -> bytes:
    take = {"id": "u1", "start_ms": 0, "window_end_ms": 1000, "dub_text": "texto da aula",
            "wav_path": str(wav), "duration_ms": 900, "sample_rate": 48000, "target_ms": None,
            "attempts": 1, "cached": False, "over_window_ms": 0, "status": "ok"}  # fmt: skip
    return json.dumps({"schema_version": 1, "batch_ordinal": 0, "engine": {}, "voice_id": "v",
                       "synthesized": 1, "takes": [take]}).encode()  # fmt: skip


def attempt(s: Session, task: Task, status: str) -> TaskAttempt:
    att = TaskAttempt(id=new_id("att"), task_id=task.id, attempt_no=1, worker_session_id="w",
                      config_effective_json="{}", started_at=utcnow_iso(),
                      ended_at=None if status == "running" else "2020-01-01T00:00:00.000Z",
                      status=status, error_code=None, log_ref=None, metrics_json="{}")  # fmt: skip
    s.add(att)
    s.flush()
    return att


def tmp_attempt_dir(ws: Workspace, task: Task, att: TaskAttempt) -> Path:
    d = ws.tmp_dir / task.job_id / task.id / att.id
    age(write(d / "partial.wav", b"p" * 100))
    age(d)
    return d


@pytest.fixture
def task(db_session: Session) -> Task:
    job = make_job(db_session, make_media(db_session).id)
    return make_task(db_session, job.id, stage="tts", state="succeeded")


def by_category(plan) -> dict[str, list[Path]]:  # noqa: ANN001
    out: dict[str, list[Path]] = {}
    for i in plan.items:
        out.setdefault(i.category, []).append(i.path)
    return out


def test_plan_lists_each_category(db_session: Session, ws: Workspace, task: Task) -> None:
    orphan = make_artifact(db_session, ws, b"orphan")
    loose = write(ws.artifacts_dir / "sha256" / "ab" / ("ab" + "0" * 62 + ".wav"))
    failed = tmp_attempt_dir(ws, task, attempt(db_session, task, "failed"))
    dead_cache = cache_entry(ws, "tts", "c" * 64)
    staging = write(ws.cache_dir / "fit" / "staging" / "k.wav")
    age(loose, staging)
    for keep in ("exports/a.mkv", "voices/v.wav", "logs/a.log", "models/m.bin", "jobs/j/m.json"):
        age(write(ws.root / keep))
    plan = plan_gc(db_session, ws, EXE, NOW)
    cats = by_category(plan)
    assert cats["orphan_artifact"] == [artifact_path(ws, orphan)]
    assert cats["loose_file"] == [loose]
    assert cats["failed_tmp"] == [failed]
    assert sorted(cats["cache_entry"]) == sorted([dead_cache, dead_cache.with_suffix(".json")])
    assert cats["staging"] == [staging]
    assert set(cats) == {"orphan_artifact", "loose_file", "failed_tmp", "cache_entry", "staging"}
    assert plan.bytes_by_category()["orphan_artifact"] == len(b"orphan")


def test_referenced_artifacts_and_live_cache_are_kept(
    db_session: Session, ws: Workspace, task: Task, tmp_path: Path
) -> None:
    key = "d" * 64
    cache_entry(ws, "tts", key)
    # the doc's absolute path may point elsewhere (moved workspace): the key decides
    make_artifact(db_session, ws, takes_doc(tmp_path / "old ws" / f"{key}.wav"), "dub_takes",
                  "json", task, role="takes")  # fmt: skip
    att = attempt(db_session, task, "succeeded")
    plan = plan_gc(db_session, ws, EXE, NOW)
    assert plan.items == [], plan.items
    assert att.status == "succeeded"


def test_safety_window_keeps_recent_files(db_session: Session, ws: Workspace) -> None:
    art = make_artifact(db_session, ws, b"recent")
    now = time.time()
    os.utime(artifact_path(ws, art), (now, now))
    assert plan_gc(db_session, ws, EXE, NOW).items == []


def test_running_attempt_tmp_is_kept(db_session: Session, ws: Workspace, task: Task) -> None:
    tmp_attempt_dir(ws, task, attempt(db_session, task, "running"))
    assert plan_gc(db_session, ws, EXE, NOW).items == []


def test_unparseable_doc_aborts_cache_category(
    db_session: Session, ws: Workspace, task: Task
) -> None:
    cache_entry(ws, "tts", "e" * 64)
    doc = make_artifact(db_session, ws, b"{not json", "dub_takes", "json", task, role="takes")
    orphan = make_artifact(db_session, ws, b"orphan 2")
    cats = by_category(plan_gc(db_session, ws, EXE, NOW))
    assert "cache_entry" not in cats
    assert cats["orphan_artifact"] == [artifact_path(ws, orphan)]
    assert artifact_path(ws, doc).is_file()


def test_apply_rechecks_before_delete(db_session: Session, ws: Workspace, task: Task) -> None:
    orphan = make_artifact(db_session, ws, b"orphan")
    plan = plan_gc(db_session, ws, EXE, NOW)
    record_output(db_session, task.id, "late", orphan)  # referenced after the plan
    result = apply_gc(db_session, ws, plan, EXE, NOW)
    assert result.removed == 0 and result.errors == []
    assert artifact_path(ws, orphan).is_file()
    assert db_session.get(Artifact, orphan.id) is not None


def test_apply_removes_and_reports_errors(
    db_session: Session, ws: Workspace, task: Task, monkeypatch: pytest.MonkeyPatch
) -> None:
    orphan = make_artifact(db_session, ws, b"orphan")
    stuck = write(ws.cache_dir / "tts" / "staging" / "stuck.wav")
    gone = write(ws.cache_dir / "tts" / "staging" / "gone.wav")
    age(stuck, gone)
    plan = plan_gc(db_session, ws, EXE, NOW)
    real_unlink = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self.name == "stuck.wav":
            raise PermissionError("in use")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    result = apply_gc(db_session, ws, plan, EXE, NOW)
    assert result.removed == 2 and result.errors == [(str(stuck), "PermissionError")]
    assert not artifact_path(ws, orphan).exists() and not gone.exists() and stuck.exists()
    assert db_session.get(Artifact, orphan.id) is None
    assert result.freed_bytes == len(b"orphan") + 1


def test_verify_all_requeues_when_asked(db_session: Session, ws: Workspace, task: Task) -> None:
    art = make_artifact(db_session, ws, b"good", task=task)
    artifact_path(ws, art).write_bytes(b"bad!")
    rep = verify_all(db_session, ws, requeue=False)
    assert rep.checked == 1 and rep.bad == [art.id] and task.state == "succeeded"
    rep = verify_all(db_session, ws, requeue=True)
    assert rep.bad == [art.id] and task.state == "ready"
    assert db_session.scalars(select(Task).where(Task.id == task.id)).one().state == "ready"


@pytest.mark.parametrize("stopped", ["cancelled", "failed"])
def test_verify_apply_never_revives_a_stopped_job(
    db_session: Session, ws: Workspace, task: Task, stopped: str
) -> None:
    from babelith.infrastructure.db.models import Job

    job = db_session.get(Job, task.job_id)
    assert job is not None
    job.state = stopped  # pyright: ignore[reportAttributeAccessIssue]
    job.desired_state = "cancelled" if stopped == "cancelled" else "active"  # pyright: ignore[reportAttributeAccessIssue]
    art = make_artifact(db_session, ws, b"good", task=task)
    artifact_path(ws, art).write_bytes(b"bad!")
    rep = verify_all(db_session, ws, requeue=True)
    assert rep.bad == [art.id]  # still reported
    assert job.state == stopped and task.state == "succeeded"  # but left as the user left it
