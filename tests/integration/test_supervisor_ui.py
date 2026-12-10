"""WorkerSupervisor with a real ``python -m babelith worker run`` child (ADR 0009 §5)."""

import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import psutil
import pytest
import yaml
from fastapi.testclient import TestClient

from babelith.api.app import create_app
from babelith.api.errors import ApiError
from babelith.api.state import build_state
from babelith.application.context import open_context
from babelith.infrastructure.workspace import Workspace
from babelith.ui.supervisor import WorkerInfo, WorkerSupervisor, worker_command

REPO = Path(__file__).resolve().parents[2]


def _wait(cond: Callable[[], bool], timeout_s: float = 60) -> None:
    deadline = time.monotonic() + timeout_s
    while not cond():
        assert time.monotonic() < deadline, "timeout"
        time.sleep(0.1)


def _profiles(tmp: Path, asr_behavior: dict[str, object] | None = None) -> Path:
    d = tmp / "perfis"
    d.mkdir(exist_ok=True)
    prof = yaml.safe_load((REPO / "config" / "profiles" / "fake.yaml").read_text("utf-8"))
    prof["params"]["asr"]["behavior"] = asr_behavior or {}
    (d / "fake.yaml").write_text(yaml.safe_dump(prof, allow_unicode=True), "utf-8")
    return d


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return Workspace.open(tmp_path / "ws 明 ação")


def _env(profiles: Path) -> dict[str, str]:
    return {**os.environ, "PYTHONIOENCODING": "utf-8", "BABELITH_PROFILES_DIR": str(profiles)}


@pytest.fixture
def sup(ws: Workspace, tmp_path: Path) -> Iterator[WorkerSupervisor]:
    s = WorkerSupervisor(ws, worker_command(ws.root), _env(_profiles(tmp_path)), stop_timeout_s=30)
    yield s
    s.close()


def _running(s: WorkerSupervisor) -> Callable[[], bool]:
    return lambda: s.info().status == "running"


def test_start_then_graceful_stop(sup: WorkerSupervisor) -> None:
    assert sup.info().status == "stopped"
    first = sup.start()
    assert first.status in ("starting", "running")
    _wait(_running(sup))
    pid = sup.info().pid
    assert pid is not None
    assert sup.start().pid == pid  # idempotent
    info = sup.stop()
    assert (info.status, info.last_exit_code) == ("stopped", 0)
    assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE


def test_child_crash_becomes_stopped_with_exit_code(sup: WorkerSupervisor) -> None:
    sup.start()
    _wait(_running(sup))
    pid = sup.info().pid
    assert pid is not None
    psutil.Process(pid).kill()
    _wait(lambda: sup.info().status == "stopped", 20)
    info = sup.info()
    assert info.last_exit_code not in (None, 0)
    sup.start()  # can start again
    _wait(_running(sup))


def _has_engine_child(pid: int) -> bool:
    """Whether the worker tree runs the fake engine; a short-lived child (ffmpeg) may exit
    between listing and reading its command line, which is not an error here."""
    for child in psutil.Process(pid).children(recursive=True):
        try:
            if "fake_engine" in " ".join(child.cmdline()):
                return True
        except (psutil.Error, ProcessLookupError):
            continue
    return False


@pytest.mark.ffmpeg
def test_kills_after_timeout(ws: Workspace, tmp_path: Path, video_with_audio: Path) -> None:
    env = _env(_profiles(tmp_path, {"delay_ms": 60_000}))
    cli = [sys.executable, "-m", "babelith", "--workspace", str(ws.root)]
    r = subprocess.run([*cli, "import", str(video_with_audio), "--json"], env=env,
                       capture_output=True, text=True, encoding="utf-8", check=True)  # fmt: skip
    media_id = __import__("json").loads(r.stdout)["items"][0]["media_id"]
    subprocess.run([*cli, "jobs", "create", "--media", media_id, "--source", "en", "--target",
                    "pt-BR", "--profile", "fake", "--mode", "subtitles"],
                   env=env, capture_output=True, check=True)  # fmt: skip
    s = WorkerSupervisor(ws, worker_command(ws.root), env, stop_timeout_s=2)
    try:
        s.start()
        _wait(lambda: _has_engine_child(s.info().pid or 0), 60)
        root = psutil.Process(s.info().pid or 0)
        tree = [root, *root.children(recursive=True)]
        t0 = time.monotonic()
        info = s.stop()
        assert info.status == "stopped" and time.monotonic() - t0 < 20
        gone, alive = psutil.wait_procs(tree, timeout=10)
        assert not alive, alive
        assert gone
    finally:
        s.close()


def test_external_worker_is_detected_and_not_controlled(
    ws: Workspace, sup: WorkerSupervisor, tmp_path: Path
) -> None:
    ext = subprocess.Popen(worker_command(ws.root), env=_env(_profiles(tmp_path)),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
    try:
        _wait(lambda: sup.info().status == "external", 60)
        pid = sup.info().pid
        assert pid == ext.pid or pid in {c.pid for c in psutil.Process(ext.pid).children(True)}
        with pytest.raises(ApiError) as ei:
            sup.start()
        assert (ei.value.status, ei.value.code) == (409, "WORKER_EXTERNAL")
        with pytest.raises(ApiError):
            sup.stop()
    finally:
        tree = [psutil.Process(ext.pid), *psutil.Process(ext.pid).children(recursive=True)]
        for p in tree:
            p.kill()
        psutil.wait_procs(tree, timeout=10)


def test_worker_routes(ws: Workspace, tmp_path: Path) -> None:
    ctx = open_context(ws.root)
    state = build_state(ctx, port=8765)
    state.supervisor = WorkerSupervisor(ws, worker_command(ws.root), _env(_profiles(tmp_path)),
                                        stop_timeout_s=30)  # fmt: skip
    base = "http://127.0.0.1:8765"
    try:
        with TestClient(create_app(state), base_url=base) as c:
            key = state.security.launch_key
            code = c.post("/auth/code", headers={"X-Babelith-Launch-Key": key}).json()["code"]
            c.get(f"/auth/bootstrap?code={code}", follow_redirects=False)
            c.headers.update({"Origin": base, "X-Babelith": "1"})
            assert c.get("/api/v1/worker").json()["status"] == "stopped"
            assert c.post("/api/v1/worker/start").status_code == 200
            _wait(lambda: c.get("/api/v1/worker").json()["status"] == "running")
            body = c.post("/api/v1/worker/stop").json()
            assert body["status"] == "stopped" and body["last_exit_code"] == 0
    finally:
        state.supervisor.close()
        state.close()


def test_info_without_supervisor_reads_the_lock(ws: Workspace) -> None:
    from babelith.ui.supervisor import observe

    assert observe(ws) == WorkerInfo("stopped", None, None, None)


def test_stale_lock_holder_is_not_external(ws: Workspace) -> None:
    from babelith.ui.supervisor import observe

    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    ws.lock_path.write_bytes(b"\0" + f'{{"pid": {dead.pid}}}'.encode())
    assert observe(ws).status == "stopped"


def test_worker_command_uses_this_interpreter(ws: Workspace) -> None:
    cmd = worker_command(ws.root)
    assert cmd[0] == sys.executable and cmd[1:3] == ["-m", "babelith"]
    assert cmd[-2:] == ["worker", "run"]
    assert shutil.which(cmd[0]) or Path(cmd[0]).is_file()
