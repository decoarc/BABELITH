from pathlib import Path

from babelith.config.settings import load_settings, save_settings
from babelith.infrastructure.workspace import Workspace


def test_ui_settings_defaults_and_roundtrip(tmp_path: Path) -> None:
    ws = Workspace.open(tmp_path / "ws")
    s = load_settings(ws)
    assert (s.ui.port, s.ui.autostart_worker, s.ui.worker_stop_timeout_s, s.ui.import_roots) == (
        8765,
        True,
        120,
        [],
    )
    s.ui.import_roots.append("D:\\cursos\\pintura 明 🎨")
    save_settings(ws, s)
    assert load_settings(ws).ui.import_roots == ["D:\\cursos\\pintura 明 🎨"]


def test_save_settings_keeps_execution_values(tmp_path: Path) -> None:
    ws = Workspace.open(tmp_path / "ws")
    (ws.root / "config.yaml").write_text(
        "schema_version: 1\nexecution:\n  min_free_disk_mb: 10\n", "utf-8"
    )
    s = load_settings(ws)
    s.ui.port = 9000
    save_settings(ws, s)
    again = load_settings(ws)
    assert (again.execution.min_free_disk_mb, again.ui.port) == (10, 9000)
