import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from babelith.application.context import open_context
from babelith.infrastructure.workspace import Workspace
from babelith.ui.server import (
    ServerRecord,
    find_running,
    pick_port,
    read_record,
    run_ui,
    write_record,
)

REPO = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _port_of(sock: socket.socket) -> int:
    try:
        return int(sock.getsockname()[1])
    finally:
        sock.close()


@pytest.mark.parametrize("host", ["127.0.0.1", "0.0.0.0"])
def test_pick_port_skips_busy_port(host: str) -> None:
    busy = socket.socket()
    busy.bind((host, 0))  # a wildcard listener must count as busy too (Windows)
    busy.listen()
    port = int(busy.getsockname()[1])
    try:
        got = _port_of(pick_port(port, span=20))
        assert port < got <= port + 20
    finally:
        busy.close()


def test_pick_port_keeps_free_port_and_holds_it() -> None:
    port = _free_port()
    sock = pick_port(port)
    try:
        assert sock.getsockname()[1] == port
        other = socket.socket()
        with pytest.raises(OSError):
            other.bind(("127.0.0.1", port))
        other.close()
    finally:
        sock.close()


def test_second_instance_while_first_starts_does_not_start_another(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from babelith.infrastructure.lock import WorkerLock

    ctx = open_context(tmp_path / "ws")
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("x", "utf-8")
    with WorkerLock(ctx.ws.ui_dir / "server.lock", "ui"):  # the first server, still starting
        code = run_ui(ctx, open_browser_=False, port=None, web_dist=dist, wait_s=0.5)
    assert code == 5
    assert "já está abrindo" in capsys.readouterr().err
    assert read_record(ctx.ws) is None


def test_record_roundtrip(tmp_path: Path) -> None:
    ws = Workspace.open(tmp_path / "ws")
    rec = ServerRecord(pid=123, port=8765, launch_key="k", started_at="2026-12-04T00:00:00Z")
    write_record(ws, rec)
    assert read_record(ws) == rec
    assert json.loads((ws.ui_dir / "server.json").read_text("utf-8"))["port"] == 8765


def test_find_running_discards_stale_record(tmp_path: Path) -> None:
    ws = Workspace.open(tmp_path / "ws")
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    write_record(ws, ServerRecord(pid=dead.pid, port=_free_port(), launch_key="k",
                                  started_at="2026-12-04T00:00:00Z"))  # fmt: skip
    assert find_running(ws) is None
    assert not (ws.ui_dir / "server.json").exists()


def test_ui_without_dist_exits_3(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ctx = open_context(tmp_path / "ws")
    code = run_ui(ctx, open_browser_=False, port=None, web_dist=tmp_path / "sem-dist")
    assert code == 3
    err = capsys.readouterr().err
    assert "pnpm --dir web install" in err and "pnpm --dir web build" in err


@pytest.mark.skipif(sys.platform != "win32", reason="atalhos .lnk são do Windows")
def test_install_shortcut_writes_lnk(tmp_path: Path) -> None:
    from babelith.ui.shortcut import install_shortcut

    dirs = [tmp_path / "Área de Trabalho", tmp_path / "Programas 明"]
    for d in dirs:
        d.mkdir()
    made = install_shortcut(REPO, dirs=dirs)
    assert made == [d / "BABELITH.lnk" for d in dirs]
    assert all(p.is_file() and p.stat().st_size > 0 for p in made)
    desktop = install_shortcut(REPO, dirs=dirs, command="desktop")
    assert desktop == [d / "BABELITH Desktop.lnk" for d in dirs]
    assert all(p.is_file() and p.stat().st_size > 0 for p in desktop)


def test_openapi_file_is_current() -> None:
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "m7" / "export_openapi.py"),
                        "--check"], cwd=REPO, capture_output=True, text=True)  # fmt: skip
    assert r.returncode == 0, r.stdout + r.stderr
