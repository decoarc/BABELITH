"""Shared CLI plumbing: application context, exit codes, error rendering."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

import typer
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from babelith.config.settings import Settings, load_settings
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.infrastructure.db.engine import make_engine, session_scope, upgrade
from babelith.infrastructure.logs import setup_logging
from babelith.infrastructure.workspace import Workspace

REPO_ROOT = Path(__file__).resolve().parents[3]

EXIT_OK = 0
EXIT_INVALID = 2
EXIT_DEPENDENCY = 3
EXIT_FAILED = 4
EXIT_CONFLICT = 5

_INVALID = {ErrorCode.INVALID_INPUT, ErrorCode.UNSUPPORTED_LANGUAGE, ErrorCode.NO_AUDIO_STREAM}
_DEPENDENCY = {ErrorCode.MODEL_NOT_INSTALLED, ErrorCode.ENGINE_INCOMPATIBLE}


@dataclass
class AppContext:
    ws: Workspace
    db: Engine
    settings: Settings
    profiles_dir: Path
    engines_path: Path
    repo_root: Path

    @contextmanager
    def session(self) -> Generator[Session]:
        with session_scope(self.db) as s:
            yield s


def open_context(
    ws_override: Path | None,
    *,
    profiles_dir: Path | None = None,
    engines_path: Path | None = None,
) -> AppContext:
    ws = Workspace.open(ws_override)
    setup_logging(ws)
    upgrade(ws.db_path)
    return AppContext(
        ws=ws,
        db=make_engine(ws.db_path),
        settings=load_settings(ws),
        profiles_dir=profiles_dir or REPO_ROOT / "config" / "profiles",
        engines_path=engines_path or REPO_ROOT / "config" / "engines.yaml",
        repo_root=REPO_ROOT,
    )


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
