"""Windows shortcut that opens the UI (ADR 0009 §12)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Literal

from babelith.domain.errors import BabelithError, ErrorCode

# WScript.Shell saves .lnk files through an ANSI path: write to an ASCII temp name, then move
# (Move-Item handles Unicode). Inputs come in a UTF-8 JSON file, never through a command string.
_PS = r"""
$ErrorActionPreference = 'Stop'
$cfg = Get-Content -Raw -Encoding UTF8 -LiteralPath $args[0] | ConvertFrom-Json
$shell = New-Object -ComObject WScript.Shell
foreach ($dir in $cfg.dirs) {
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ('babelith-' + [guid]::NewGuid() + '.lnk')
    $lnk = $shell.CreateShortcut($tmp)
    $lnk.TargetPath = $cfg.target
    $lnk.Arguments = $cfg.arguments
    $lnk.WorkingDirectory = $cfg.workdir
    $lnk.WindowStyle = 7
    $lnk.Description = 'BABELITH'
    $lnk.Save()
    Move-Item -LiteralPath $tmp -Destination (Join-Path $dir $cfg.name) -Force
}
"""

_DIRS_PS = (
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
    "[Environment]::GetFolderPath('Desktop'); [Environment]::GetFolderPath('Programs')"
)


def _default_dirs() -> list[Path]:
    out = subprocess.run(["powershell", "-NoProfile", "-Command", _DIRS_PS],
                         capture_output=True, check=True)  # fmt: skip
    text = out.stdout.decode("utf-8", "replace").lstrip("﻿")
    return [Path(line.strip()) for line in text.splitlines() if line.strip()]


def install_shortcut(
    repo_root: Path,
    dirs: list[Path] | None = None,
    *,
    command: Literal["ui", "desktop"] = "ui",
) -> list[Path]:
    """Install the browser or desktop shortcut on the Desktop and Start menu."""
    if sys.platform != "win32":
        raise BabelithError(ErrorCode.INVALID_INPUT, "atalhos só existem no Windows")
    uv = shutil.which("uv")
    if uv is None:
        raise BabelithError(ErrorCode.INVALID_INPUT, "uv não encontrado no PATH")
    targets = dirs if dirs is not None else _default_dirs()
    name = "BABELITH Desktop.lnk" if command == "desktop" else "BABELITH.lnk"
    no_sync = " --no-sync" if command == "desktop" else ""
    arguments = f'run{no_sync} --project "{repo_root}" babelith {command}'
    cfg = {"target": uv, "arguments": arguments, "workdir": str(repo_root),
           "dirs": [str(d) for d in targets], "name": name}  # fmt: skip
    with tempfile.TemporaryDirectory() as tmp:
        script, data = Path(tmp) / "atalho.ps1", Path(tmp) / "atalho.json"
        script.write_text(_PS, "utf-8-sig")  # BOM: Windows PowerShell reads it as UTF-8
        data.write_text(json.dumps(cfg, ensure_ascii=False), "utf-8")
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(script), str(data)], capture_output=True)  # fmt: skip
    if r.returncode != 0:
        raise BabelithError(ErrorCode.INVALID_INPUT, "não foi possível criar o atalho",
                            {"stderr": r.stderr.decode("utf-8", "replace")[-500:]})  # fmt: skip
    return [d / name for d in targets]
