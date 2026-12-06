"""Native dialogs and dropped file paths reach the desktop UI."""

from __future__ import annotations

import json
from typing import cast

import webview
from webview.window import Window

from babelith.ui.desktop import DesktopApi, _forward_drop


class FakeWindow:
    def __init__(self) -> None:
        self.scripts: list[str] = []

    def create_file_dialog(
        self, dialog_type: int, *, file_types: tuple[str, ...] = ()
    ) -> tuple[str, ...]:
        if dialog_type == webview.FileDialog.FOLDER:
            return (r"D:\Cursos\Pintura 明",)
        assert file_types == ("Vídeos (*.mp4;*.mkv;*.mov;*.avi;*.webm)",)
        return (r"D:\Cursos\aula 明.mkv",)

    def run_js(self, script: str) -> None:
        self.scripts.append(script)


def test_native_dialogs_return_selected_paths() -> None:
    bridge = DesktopApi()
    bridge._window = cast(Window, FakeWindow())
    assert bridge.choose_folder() == r"D:\Cursos\Pintura 明"
    assert bridge.choose_video() == r"D:\Cursos\aula 明.mkv"


def test_drop_forwards_unicode_path_as_js_data() -> None:
    fake = FakeWindow()
    path = r"D:\Cursos\aula 明 'final'.mkv"
    _forward_drop(
        cast(Window, fake),
        {"dataTransfer": {"files": [{"name": "aula 明 'final'.mkv", "pywebviewFullPath": path}]}},
    )
    assert len(fake.scripts) == 1
    assert json.dumps(path, ensure_ascii=False) in fake.scripts[0]
    assert "babelith:video-drop" in fake.scripts[0]
    _forward_drop(cast(Window, fake), {"dataTransfer": {"files": [{"name": "missing.mkv"}]}})
    assert len(fake.scripts) == 1
