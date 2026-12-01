"""Shared CLI plumbing: application context, exit codes, error rendering."""

from __future__ import annotations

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
