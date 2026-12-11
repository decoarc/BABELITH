"""Shared CLI plumbing: application context, exit codes, error rendering."""

from __future__ import annotations

import io
import sys
from pathlib import Path
from typing import NoReturn

import typer

from babelith.application.context import REPO_ROOT, AppContext, open_context
from babelith.domain.errors import BabelithError, ErrorCode

__all__ = ["REPO_ROOT", "AppContext", "open_context"]

EXIT_OK = 0
EXIT_INVALID = 2
EXIT_DEPENDENCY = 3
EXIT_FAILED = 4
EXIT_CONFLICT = 5

_INVALID = {ErrorCode.INVALID_INPUT, ErrorCode.UNSUPPORTED_LANGUAGE, ErrorCode.NO_AUDIO_STREAM}
_DEPENDENCY = {ErrorCode.MODEL_NOT_INSTALLED, ErrorCode.ENGINE_INCOMPATIBLE}


def ensure_utf8_output() -> None:
    """Write stdout/stderr as UTF-8 when Python picked a legacy code page.

    On Windows a redirected or piped stream (Git Bash, a log file) defaults to the ANSI
    code page, and printing a course or file name in CJK raises UnicodeEncodeError.
    """
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if isinstance(stream, io.TextIOWrapper) and encoding != "utf8":
            stream.reconfigure(encoding="utf-8")


def exit_for(err: BabelithError) -> int:
    if "exit" in err.details:
        return int(err.details["exit"])
    if err.code in _INVALID:
        return EXIT_INVALID
    if err.code in _DEPENDENCY:
        return EXIT_DEPENDENCY
    return EXIT_FAILED


def fail(err: BabelithError) -> NoReturn:
    typer.echo(f"erro [{err.code}]: {err.message}", err=True)
    raise typer.Exit(exit_for(err))


def workspace_option(ctx: typer.Context) -> Path | None:
    obj = ctx.find_root().obj
    return obj.get("workspace") if isinstance(obj, dict) else None  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
