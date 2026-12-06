"""Native desktop window around the existing local UI server."""

from __future__ import annotations

import json
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import cast

import httpx
from webview.window import Window

from babelith.application.context import AppContext
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.ui.server import ServerRecord, bootstrap_url, read_record, run_ui


class DesktopApi:
    def __init__(self) -> None:
        self._window: Window | None = None

    def choose_folder(self) -> str | None:
        import webview

        selected = (
            self._window.create_file_dialog(webview.FileDialog.FOLDER) if self._window else None
        )
        return selected[0] if selected else None

    def choose_video(self) -> str | None:
        import webview

        selected = (
            self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                file_types=("Vídeos (*.mp4;*.mkv;*.mov;*.avi;*.webm)",),
            )
            if self._window
            else None
        )
        return selected[0] if selected else None


def _forward_drop(window: Window, event: object) -> None:
    if not isinstance(event, dict):
        return
    data = cast(dict[str, object], event)
    transfer: object = data.get("dataTransfer") or data.get("domTransfer")
    if not isinstance(transfer, dict):
        return
    files: object = cast(dict[str, object], transfer).get("files")
    if not isinstance(files, list) or not files:
        return
    first: object = cast(object, files[0])
    path: object = (
        cast(dict[str, object], first).get("pywebviewFullPath")
        if isinstance(first, dict)
        else first
    )
    if not isinstance(path, str):
        return
    window.run_js(
        "window.dispatchEvent(new CustomEvent('babelith:video-drop', "
        f"{{detail: {json.dumps(path, ensure_ascii=False)}}}));"
    )


def _ready(rec: ServerRecord) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{rec.port}/health", timeout=0.5).is_success
    except httpx.HTTPError:
        return False


def open_window(url: str) -> None:
    import webview
    from webview.dom import DOMEventHandler

    bridge = DesktopApi()
    window = webview.create_window(  # pyright: ignore[reportUnknownMemberType]
        "BABELITH", url, js_api=bridge, width=1280, height=800, min_size=(900, 600)
    )
    if window is None:
        raise RuntimeError("não foi possível criar a janela do BABELITH")
    bridge._window = window  # pyright: ignore[reportPrivateUsage]

    def allow_drag(_event: object) -> None:
        pass

    def on_drop(event: object) -> None:
        _forward_drop(window, event)

    def attach_drop() -> None:
        window.dom.document.events.dragover += DOMEventHandler(allow_drag, prevent_default=True)  # pyright: ignore[reportOperatorIssue]
        window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True)  # pyright: ignore[reportOperatorIssue]

    window.events.loaded += attach_drop
    if sys.platform == "win32":
        webview.start(gui="edgechromium")
    else:
        webview.start()


def run_desktop(
    ctx: AppContext,
    *,
    window: Callable[[str], None] = open_window,
    ready_timeout_s: float = 60.0,
    web_dist: Path | None = None,
) -> int:
    """Open one native window; stop only the UI server started by this window."""
    existing = read_record(ctx.ws)
    if existing is not None and _ready(existing):
        window(bootstrap_url(existing))
        return 0

    stop = threading.Event()
    result: dict[str, int] = {}
    errors: list[Exception] = []

    def serve() -> None:
        try:
            result["code"] = run_ui(
                ctx, open_browser_=False, port=None, web_dist=web_dist, stop_event=stop
            )
        except Exception as e:
            errors.append(e)

    server_thread = threading.Thread(target=serve, daemon=True, name="desktop-ui-server")
    server_thread.start()
    try:
        deadline = time.monotonic() + ready_timeout_s
        while True:
            rec = read_record(ctx.ws)
            if rec is not None and _ready(rec):
                window(bootstrap_url(rec))
                return result.get("code", 0)
            if not server_thread.is_alive():
                if errors:
                    raise errors[0]
                return result.get("code", 4)
            if time.monotonic() >= deadline:
                raise BabelithError(
                    ErrorCode.ENGINE_INCOMPATIBLE, "a janela não conseguiu iniciar o servidor local"
                )
            time.sleep(0.2)
    finally:
        stop.set()
        server_thread.join(timeout=ctx.settings.ui.worker_stop_timeout_s + 30)
