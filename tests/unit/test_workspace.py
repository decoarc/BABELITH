import os
from pathlib import Path

import pytest

from babelith.domain.errors import BabelithError
from babelith.infrastructure.workspace import Workspace, assert_output_outside, safe_join


def test_safe_join_blocks_traversal(tmp_path: Path) -> None:
    with pytest.raises(BabelithError):
        safe_join(tmp_path, "..", "x")
    with pytest.raises(BabelithError):
        safe_join(tmp_path, r"C:\Windows" if os.name == "nt" else "/etc")
    with pytest.raises(BabelithError):
        safe_join(tmp_path, "a/../../b")
    assert safe_join(tmp_path, "jobs", "明暗 ação") == tmp_path / "jobs" / "明暗 ação"


def test_safe_join_refuses_symlink_component(tmp_path: Path) -> None:
    target = tmp_path / "outside"
    target.mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    try:
        (ws / "link").symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("sem privilégio para criar symlink")
    with pytest.raises(BabelithError):
        safe_join(ws, "link", "f.txt")


def test_output_inside_source_refused(tmp_path: Path) -> None:
    with pytest.raises(BabelithError):
        assert_output_outside(tmp_path / "a.mkv", tmp_path / "a.mkv")
    with pytest.raises(BabelithError):
        assert_output_outside(tmp_path / "src" / "out.mkv", tmp_path / "src")
    assert_output_outside(tmp_path / "exports" / "a.mkv", tmp_path / "src" / "a.mkv")


def test_workspace_open_creates_layout(tmp_path: Path) -> None:
    ws = Workspace.open(tmp_path / "ws 明")
    for d in (ws.artifacts_dir, ws.db_path.parent, ws.logs_dir, ws.tmp_dir, ws.jobs_dir,
              ws.exports_dir, ws.voices_dir, ws.models_dir):  # fmt: skip
        assert d.is_dir()
    assert ws.lock_path == ws.root / "worker.lock"
    assert ws.runtimes_registry == ws.root / "runtimes.json"
    assert ws.db_path == ws.root / "db" / "babelith.sqlite3"


def test_workspace_open_defaults_to_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BABELITH_WORKSPACE", str(tmp_path / "w"))
    assert Workspace.open().root == tmp_path / "w"


@pytest.mark.skipif(os.name != "nt", reason="junction é recurso do Windows")
def test_safe_join_refuses_windows_junction(tmp_path: Path) -> None:
    import subprocess

    target = tmp_path / "outside"
    target.mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(ws / "junc"), str(target)],
        check=True,
        capture_output=True,
    )
    with pytest.raises(BabelithError):
        safe_join(ws, "junc", "f.txt")
