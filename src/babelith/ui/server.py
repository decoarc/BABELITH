"""`babelith ui`: one server per workspace on 127.0.0.1, the worker as its child, and a browser
opened through a one-time code (ADR 0009 §4–§6)."""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import socket
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx
import psutil

from babelith.application.context import AppContext
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import utcnow_iso
from babelith.infrastructure.workspace import Workspace

DEFAULT_WEB_DIST = Path(__file__).resolve().parents[3] / "web" / "dist"
EXIT_DEPENDENCY = 3


@dataclass(frozen=True)
class ServerRecord:
    pid: int
    port: int
    launch_key: str
    started_at: str


def _record_path(ws: Workspace) -> Path:
    return ws.ui_dir / "server.json"


def write_record(ws: Workspace, rec: ServerRecord) -> None:
    path = _record_path(ws)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(asdict(rec)), "utf-8")
    os.replace(tmp, path)


def read_record(ws: Workspace) -> ServerRecord | None:
    try:
        data = json.loads(_record_path(ws).read_text("utf-8"))
        return ServerRecord(int(data["pid"]), int(data["port"]), str(data["launch_key"]),
                            str(data["started_at"]))  # fmt: skip
    except (OSError, ValueError, KeyError, TypeError):
        return None


def pick_port(preferred: int, span: int = 20) -> int:
    for port in range(preferred, preferred + span + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise BabelithError(ErrorCode.INVALID_INPUT,
                        f"nenhuma porta livre entre {preferred} e {preferred + span}")  # fmt: skip


def _healthy(port: int) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{port}/health", timeout=2).is_success
    except httpx.HTTPError:
        return False


def find_running(ws: Workspace) -> ServerRecord | None:
    """The live server of this workspace, or None (a stale record is removed)."""
    rec = read_record(ws)
    if rec is None:
        return None
    alive = psutil.pid_exists(rec.pid) and _healthy(rec.port)
    if not alive:
        _record_path(ws).unlink(missing_ok=True)
        return None
    return rec


def bootstrap_url(rec: ServerRecord) -> str:
    r = httpx.post(f"http://127.0.0.1:{rec.port}/auth/code",
                   headers={"X-Babelith-Launch-Key": rec.launch_key}, timeout=5)  # fmt: skip
    r.raise_for_status()
    return f"http://127.0.0.1:{rec.port}/auth/bootstrap?code={r.json()['code']}"


def open_browser(rec: ServerRecord, opener: Callable[[str], object] = webbrowser.open) -> str:
    url = bootstrap_url(rec)
    opener(url)
    return url


def _say(msg: str) -> None:
    print(msg, flush=True)


def run_ui(
    ctx: AppContext,
    *,
    open_browser_: bool,
    port: int | None,
    web_dist: Path | None = None,
) -> int:
    """Run the server in the foreground until Ctrl+C or the console window closes."""
    import uvicorn

    from babelith.api.app import create_app
    from babelith.api.state import build_state
    from babelith.ui.supervisor import WorkerSupervisor, worker_command

    ws = ctx.ws
    existing = find_running(ws)
    if existing is not None:
        url = open_browser(existing) if open_browser_ else bootstrap_url(existing)
        _say(f"O BABELITH já está aberto: {url}")
        return 0
    dist = web_dist or Path(os.environ.get("BABELITH_WEB_DIST") or DEFAULT_WEB_DIST)
    if not (dist / "index.html").is_file():
        print("erro: a interface ainda não foi compilada. Rode uma vez:\n"
              "  pnpm --dir web install\n  pnpm --dir web build", file=sys.stderr)  # fmt: skip
        return EXIT_DEPENDENCY
    chosen = pick_port(port or ctx.settings.ui.port)
    state = build_state(ctx, port=chosen, web_dist=dist,
                        launch_key=secrets.token_urlsafe(32))  # fmt: skip
    sup = WorkerSupervisor(ws, worker_command(ws.root), dict(os.environ),
                           stop_timeout_s=ctx.settings.ui.worker_stop_timeout_s)  # fmt: skip
    state.supervisor = sup
    rec = ServerRecord(os.getpid(), chosen, state.security.launch_key, utcnow_iso())
    server = uvicorn.Server(uvicorn.Config(create_app(state), host="127.0.0.1", port=chosen,
                                           log_level="warning", access_log=False))  # fmt: skip

    def when_ready() -> None:
        deadline = time.monotonic() + 30
        while not _healthy(chosen):
            if time.monotonic() > deadline or server.should_exit:
                return
            time.sleep(0.2)
        if ctx.settings.ui.autostart_worker:
            info = sup.info()
            if info.status == "external":
                _say(f"Um worker já roda fora da UI (pid {info.pid}); ele continua no terminal.")
            else:
                with contextlib.suppress(Exception):
                    sup.start()
        _say(f"BABELITH aberto em http://127.0.0.1:{chosen} — feche esta janela para sair.")
        if open_browser_:
            with contextlib.suppress(httpx.HTTPError):
                open_browser(rec)

    write_record(ws, rec)
    threading.Thread(target=when_ready, daemon=True, name="ui-ready").start()
    try:
        server.run()
    finally:
        sup.close()
        _record_path(ws).unlink(missing_ok=True)
        state.close()
    return 0
