"""Read-only engine for GETs and SSE (ADR 0009 §10) and the write retry used by mutations."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.exc import OperationalError

from babelith.api.errors import ApiError
from babelith.infrastructure.db.engine import db_url


def make_read_engine(db_path: Path) -> Engine:
    """Deferred transactions and ``query_only``: reads never take the worker's write lock."""
    eng = create_engine(db_url(db_path))

    @event.listens_for(eng, "connect")
    def _pragmas(dbapi_conn: Any, _rec: Any) -> None:  # pyright: ignore[reportUnusedFunction]
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.execute("PRAGMA query_only=ON")
        cur.close()

    return eng


def write_retry[T](fn: Callable[[], T], *, tries: int = 5, sleep_s: float = 0.2) -> T:
    """Run a write, repeating while SQLite says 'database is locked'; give up with 503."""
    for i in range(tries):
        try:
            return fn()
        except OperationalError as e:
            if "locked" not in str(e):
                raise
            if i < tries - 1:
                time.sleep(sleep_s)
    raise ApiError(503, "DB_BUSY", "banco ocupado pelo worker; tente de novo em instantes")
