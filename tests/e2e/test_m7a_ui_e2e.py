"""M7a gate: the real `babelith ui` server, the built web app and Chrome driven by Playwright
(web/e2e/m7a.spec.ts). Profile `fake`, Unicode course folder, no network mocking."""

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from test_m4_cli_e2e import _kill_tree, _profiles

from babelith.infrastructure.workspace import Workspace
from babelith.ui.server import read_record

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "web"
COURSE = "aulas 明 🎨"
pytestmark = [pytest.mark.ffmpeg, pytest.mark.slow]

_CHROME_EXE = "Google/Chrome/Application/chrome.exe"
CHROME = [
    Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / _CHROME_EXE,
    Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / _CHROME_EXE,
    Path(os.environ.get("LOCALAPPDATA", "")) / _CHROME_EXE,
    Path("/usr/bin/google-chrome"),
]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _pnpm() -> str:
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        pytest.skip("pnpm não está no PATH")
    if not (WEB / "node_modules").is_dir():
        pytest.skip("rode `pnpm --dir web install` antes")
    if not any(p.is_file() for p in CHROME):
        pytest.skip("Google Chrome não encontrado (o Playwright usa channel=chrome)")
    return pnpm


def test_m7a_ui_gate(tmp_path: Path, video_with_audio: Path) -> None:
    pnpm = _pnpm()
    build = subprocess.run([pnpm, "--dir", str(WEB), "build"], capture_output=True, text=True,
                           encoding="utf-8", timeout=300)  # fmt: skip
    assert build.returncode == 0, build.stdout + build.stderr

    root = tmp_path / "cursos"
    course = root / COURSE
    course.mkdir(parents=True)
    for i in (1, 2):
        shutil.copyfile(video_with_audio, course / f"aula {i} ação.mp4")
    ws = Workspace.open(tmp_path / "ws 明")
    profiles = _profiles(tmp_path, {"delay_ms": 1500}, upt=1)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "BABELITH_PROFILES_DIR": str(profiles)}
    port = _free_port()
    cmd = [sys.executable, "-m", "babelith", "--workspace", str(ws.root), "ui", "--no-browser",
           "--port", str(port)]  # fmt: skip
    log = (tmp_path / "ui.log").open("wb")
    server = subprocess.Popen(cmd, env=env, cwd=REPO, stdout=log, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 60
        while (rec := read_record(ws)) is None or not _healthy(rec.port):
            assert server.poll() is None, (tmp_path / "ui.log").read_text("utf-8", "replace")
            assert time.monotonic() < deadline, "servidor não subiu"
            time.sleep(0.2)
        base = f"http://127.0.0.1:{rec.port}"
        key = {"X-Babelith-Launch-Key": rec.launch_key}
        code = httpx.post(f"{base}/auth/code", headers=key).json()["code"]
        e2e_env = {**env, "BABELITH_E2E_URL": f"{base}/auth/bootstrap?code={code}",
                   "BABELITH_E2E_ROOT": str(root), "BABELITH_E2E_COURSE": COURSE}  # fmt: skip
        playwright = [pnpm, "--dir", str(WEB), "exec", "playwright", "test"]
        r = subprocess.run(playwright, env=e2e_env, capture_output=True, text=True,
                           encoding="utf-8", timeout=900)  # fmt: skip
        assert r.returncode == 0, r.stdout[-6000:] + r.stderr[-3000:]
        assert "1 passed" in r.stdout, r.stdout[-3000:]
    finally:
        _kill_tree(server)
        log.close()


def _healthy(port: int) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{port}/health", timeout=1).is_success
    except httpx.HTTPError:
        return False
