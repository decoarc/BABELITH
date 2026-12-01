import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from babelith.application.importing import discover, import_media
from babelith.domain.errors import ErrorCode
from babelith.infrastructure.db.models import Course, MediaAsset


@pytest.mark.ffmpeg
def test_import_unicode_file_is_idempotent(db_session: Session, video_with_audio: Path) -> None:
    r1 = import_media(db_session, video_with_audio, recursive=False)
    r2 = import_media(db_session, video_with_audio, recursive=False)
    assert [i.status for i in r1.items] == ["imported"]
    assert [i.status for i in r2.items] == ["existing"]
    assert r1.items[0].media_id == r2.items[0].media_id and r1.course_id is None
    m = db_session.get(MediaAsset, r1.items[0].media_id)
    assert m is not None
    assert m.duration_ms > 0 and m.audio_stream_index == 1 and len(m.sha256) == 64
    assert m.canonical_path == str(video_with_audio.resolve())


@pytest.mark.ffmpeg
def test_directory_import_skips_bad_and_continues(
    db_session: Session, tmp_path: Path, video_with_audio: Path, video_no_audio: Path
) -> None:
    d = tmp_path / "Curso 明"
    (d / "sub").mkdir(parents=True)
    shutil.copy(video_with_audio, d)
    shutil.copy(video_no_audio, d / "sub")
    (d / "notas.txt").write_text("x")
    (d / "quebrado.MKV").write_bytes(b"not a video")
    rep = import_media(db_session, d, recursive=True)
    by_status = sorted((i.status, i.error_code) for i in rep.items)
    assert by_status == [
        ("failed", ErrorCode.INVALID_INPUT),
        ("failed", ErrorCode.NO_AUDIO_STREAM),
        ("imported", None),
    ]
    assert rep.course_id is not None
    course = db_session.get(Course, rep.course_id)
    assert course is not None and course.title == "Curso 明"
    assert import_media(db_session, d, recursive=False).items[0].status == "existing"


@pytest.mark.ffmpeg
def test_dry_run_writes_nothing(db_session: Session, video_with_audio: Path) -> None:
    rep = import_media(db_session, video_with_audio, recursive=False, dry_run=True)
    assert [i.status for i in rep.items] == ["imported"] and rep.items[0].media_id is None
    assert db_session.query(MediaAsset).count() == 0


def test_discover_filters_and_sorts(tmp_path: Path) -> None:
    (tmp_path / "b.MP4").write_bytes(b"")
    (tmp_path / "a.webm").write_bytes(b"")
    (tmp_path / "c.txt").write_bytes(b"")
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "d.mkv").write_bytes(b"")
    assert [p.name for p in discover(tmp_path, recursive=False)] == ["a.webm", "b.MP4"]
    assert [p.name for p in discover(tmp_path, recursive=True)] == ["a.webm", "b.MP4", "d.mkv"]


@pytest.mark.skipif(os.name != "nt", reason="junction é recurso do Windows")
def test_discover_skips_junctions(tmp_path: Path) -> None:
    outside = tmp_path / "fora"
    outside.mkdir()
    (outside / "x.mp4").write_bytes(b"")
    root = tmp_path / "curso"
    root.mkdir()
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(root / "j"), str(outside)],
        check=True,
        capture_output=True,
    )
    assert discover(root, recursive=True) == []


@pytest.mark.ffmpeg
def test_import_commits_per_item_and_survives_os_errors(
    db_session: Session, tmp_path: Path, video_with_audio: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import babelith.application.importing as imp

    d = tmp_path / "curso"
    d.mkdir()
    shutil.copy(video_with_audio, d / "a.mp4")
    shutil.copy(video_with_audio, d / "b.mp4")
    real_hash = imp.sha256_file

    def flaky_hash(p: Path) -> str:
        if p.name == "b.mp4":
            raise PermissionError(13, "arquivo em uso")
        return real_hash(p)

    monkeypatch.setattr(imp, "sha256_file", flaky_hash)
    commits: list[int] = []
    rep = import_media(db_session, d, recursive=True, commit=lambda: commits.append(1))
    assert [(i.path.name, i.status) for i in rep.items] == [
        ("a.mp4", "imported"),
        ("b.mp4", "failed"),
    ]
    assert rep.items[1].error_code == ErrorCode.INVALID_INPUT
    assert len(commits) >= 2  # curso + cada item, não uma transação longa


def test_discover_reports_unreadable_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import babelith.application.importing as imp

    (tmp_path / "ok").mkdir()
    (tmp_path / "ok" / "a.mp4").write_bytes(b"")
    (tmp_path / "trancada").mkdir()
    real = imp.os.scandir

    def scandir(p: Any) -> Any:
        if Path(p).name == "trancada":
            raise PermissionError(13, "acesso negado")
        return real(p)

    monkeypatch.setattr(imp.os, "scandir", scandir)
    errors: list[tuple[Path, str]] = []
    assert [p.name for p in discover(tmp_path, recursive=True, errors=errors)] == ["a.mp4"]
    assert [p.name for p, _ in errors] == ["trancada"]
