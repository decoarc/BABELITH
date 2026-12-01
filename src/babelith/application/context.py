"""Application context: workspace, database, settings and config locations."""

from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from babelith.config.settings import Settings, load_settings
from babelith.infrastructure.db.engine import make_engine, session_scope, upgrade
from babelith.infrastructure.logs import setup_logging
from babelith.infrastructure.workspace import Workspace

REPO_ROOT = Path(__file__).resolve().parents[3]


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


def _profiles_override() -> Path | None:
    """``BABELITH_PROFILES_DIR``: alternative profiles folder (development and tests)."""
    value = os.environ.get("BABELITH_PROFILES_DIR")
    return Path(value) if value else None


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
        profiles_dir=profiles_dir or _profiles_override() or REPO_ROOT / "config" / "profiles",
        engines_path=engines_path or REPO_ROOT / "config" / "engines.yaml",
        repo_root=REPO_ROOT,
    )
