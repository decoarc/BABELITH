"""`babelith ui` as a real process: single instance, bootstrap and the served app."""

import contextlib
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import psutil
import pytest

from babelith.infrastructure.workspace import Workspace
from babelith.ui.server import read_record


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _kill_tree(p: subprocess.Popen[bytes]) -> None:
    try:
        root = psutil.Process(p.pid)
        procs = [*root.children(recursive=True), root]
    except psutil.NoSuchProcess:
        return
    for x in procs:
        with contextlib.suppress(psutil.NoSuchProcess):
            x.kill()
    psutil.wait_procs(procs, timeout=10)


@pytest.fixture
def web_dist(tmp_path: Path) -> Path:
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<!doctype html><title>BABELITH</title>app", "utf-8")
    (d / "assets" / "app.js").write_text("console.log(1)", "utf-8")
    return d


@pytest.fixture
def server(tmp_path: Path, web_dist: Path) -> Iterator[tuple[Workspace, int, dict[str, str]]]:
    ws = Workspace.open(tmp_path / "ws 明")
    (ws.root / "config.yaml").write_text("schema_version: 1\nui:\n  autostart_worker: false\n",
                                         "utf-8")  # fmt: skip
    port = _free_port()
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "BABELITH_WEB_DIST": str(web_dist)}
    cmd = [sys.executable, "-m", "babelith", "--workspace", str(ws.root), "ui", "--no-browser",
           "--port", str(port)]  # fmt: skip
    p = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 60
        while True:
            rec = read_record(ws)
            if rec is not None:
                try:
                    if httpx.get(f"http://127.0.0.1:{rec.port}/health", timeout=1).is_success:
                        break
                except httpx.HTTPError:
                    pass
            assert p.poll() is None, "servidor saiu"
            assert time.monotonic() < deadline, "servidor não subiu"
            time.sleep(0.2)
        yield ws, port, env
    finally:
        _kill_tree(p)


def test_server_serves_app_and_requires_bootstrap(
    server: tuple[Workspace, int, dict[str, str]],
) -> None:
    ws, port, _ = server
    base = f"http://127.0.0.1:{port}"
    rec = read_record(ws)
    assert rec is not None and rec.port == port
    with httpx.Client(base_url=base) as c:
        assert "BABELITH" in c.get("/").text
        assert c.get("/assets/app.js").text == "console.log(1)"
        assert "BABELITH" in c.get("/fila/job_1").text  # SPA route
        assert c.get("/api/v1/worker").status_code == 401
        code = c.post("/auth/code", headers={"X-Babelith-Launch-Key": rec.launch_key}).json()
        r = c.get(f"/auth/bootstrap?code={code['code']}", follow_redirects=False)
        assert r.status_code == 303
        assert c.get("/api/v1/worker").json()["status"] == "stopped"


def test_second_ui_opens_existing_server(server: tuple[Workspace, int, dict[str, str]]) -> None:
    ws, port, env = server
    cmd = [sys.executable, "-m", "babelith", "--workspace", str(ws.root), "ui", "--no-browser"]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    assert f"http://127.0.0.1:{port}/auth/bootstrap?code=" in r.stdout
    rec = read_record(ws)
    assert rec is not None and rec.port == port  # still the first server
