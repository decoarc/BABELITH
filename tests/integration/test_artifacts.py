from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from babelith.domain.errors import BabelithError, ErrorCode
from babelith.infrastructure.artifacts import artifact_path, promote, record_output, verify
from babelith.infrastructure.db.models import Artifact, Task
from babelith.infrastructure.workspace import Workspace


def write(p: Path, data: bytes) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_promote_is_content_addressed_and_idempotent(db_session: Session, ws: Workspace) -> None:
    a = write(ws.tmp_dir / "j 明" / "x ação.json", b"{}")
    b = write(ws.tmp_dir / "y.json", b"{}")
    art1 = promote(db_session, ws, a, "asr_result", "json")
    art2 = promote(db_session, ws, b, "asr_result", "json")
    assert art1.id == art2.id and not a.exists() and not b.exists()
    p = artifact_path(ws, art1)
    assert p.read_bytes() == b"{}"
    assert p.parent.name == art1.sha256[:2] and p.name == f"{art1.sha256}.json"
    assert art1.size == 2 and art1.integrity_status == "ok"
    assert db_session.scalar(select(func.count()).select_from(Artifact)) == 1


def test_partial_or_missing_refused(db_session: Session, ws: Workspace) -> None:
    with pytest.raises(BabelithError) as e:
        promote(db_session, ws, write(ws.tmp_dir / "o.wav.partial", b"x"), "audio", "wav")
    assert e.value.code is ErrorCode.INVALID_OUTPUT
    with pytest.raises(BabelithError):
        promote(db_session, ws, ws.tmp_dir / "nada.wav", "audio", "wav")


def test_verify_detects_corruption_and_missing(db_session: Session, ws: Workspace) -> None:
    art = promote(db_session, ws, write(ws.tmp_dir / "a.json", b"[1]"), "x", "json")
    assert verify(db_session, ws, art) is True
    artifact_path(ws, art).write_bytes(b"tampered")
    assert verify(db_session, ws, art) is False and art.integrity_status == "corrupt"
    artifact_path(ws, art).unlink()
    assert verify(db_session, ws, art) is False and art.integrity_status == "missing"


def test_promote_repairs_missing_file(db_session: Session, ws: Workspace) -> None:
    art = promote(db_session, ws, write(ws.tmp_dir / "a.json", b"[2]"), "x", "json")
    artifact_path(ws, art).unlink()
    verify(db_session, ws, art)
    again = promote(db_session, ws, write(ws.tmp_dir / "b.json", b"[2]"), "x", "json")
    assert again.id == art.id and again.integrity_status == "ok"
    assert artifact_path(ws, again).read_bytes() == b"[2]"


def test_record_output_idempotent(db_session: Session, ws: Workspace, task: Task) -> None:
    art = promote(db_session, ws, write(ws.tmp_dir / "o.json", b"{}"), "asr_result", "json")
    other = promote(db_session, ws, write(ws.tmp_dir / "p.json", b"[]"), "asr_result", "json")
    assert record_output(db_session, task.id, "asr", art) is True
    assert record_output(db_session, task.id, "asr", art) is False
    with pytest.raises(BabelithError):
        record_output(db_session, task.id, "asr", other)
