"""The desktop shell reuses the real local server and shuts down its own server."""

from __future__ import annotations

import socket
from pathlib import Path

import httpx

from babelith.application.context import open_context
from babelith.ui.desktop import run_desktop
from babelith.ui.server import read_record


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_desktop_window_authenticates_and_stops_its_server(tmp_path: Path) -> None:
    ctx = open_context(tmp_path / "ws")
    ctx.settings.ui.port = _free_port()
    ctx.settings.ui.autostart_worker = False
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("desktop-ok", encoding="utf-8")
    seen: list[str] = []

    def window(url: str) -> None:
        with httpx.Client(follow_redirects=True) as client:
            response = client.get(url)
            assert response.status_code == 200
            assert response.text == "desktop-ok"
            summary = client.get(f"http://127.0.0.1:{ctx.settings.ui.port}/api/v1/system/summary")
            assert summary.status_code == 200
        seen.append(url)

    assert run_desktop(ctx, window=window, web_dist=dist, ready_timeout_s=10) == 0
    assert len(seen) == 1
    assert read_record(ctx.ws) is None
