"""Server-wide state shared by the routes."""

from __future__ import annotations

import secrets
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from babelith.api.operations import OperationRegistry
from babelith.api.readdb import make_read_engine, write_retry
from babelith.api.schemas import DoctorOut
from babelith.api.security import SessionSecurity
from babelith.application.context import AppContext
from babelith.ui.supervisor import WorkerSupervisor


@dataclass
class ApiState:
    ctx: AppContext
    read_db: Engine
    port: int
    security: SessionSecurity
    web_dist: Path | None = None
    supervisor: WorkerSupervisor | None = None
    doctor_cache: tuple[float, DoctorOut] | None = None
    usage_cache: tuple[float, int] | None = None
    operations: OperationRegistry = field(default_factory=OperationRegistry)
    write_tries: int = 5
    write_sleep_s: float = 0.2

    @contextmanager
    def read(self) -> Generator[Session]:
        s = Session(self.read_db, expire_on_commit=False)
        try:
            yield s
        finally:
            s.rollback()
            s.close()

    @contextmanager
    def write(self) -> Generator[Session]:
        with self.ctx.session() as s:
            yield s

    def run_write[T](self, fn: Callable[[Session], T]) -> T:
        """One write transaction, repeated while SQLite is locked; 503 ``DB_BUSY`` after that."""

        def once() -> T:
            with self.write() as s:
                return fn(s)

        return write_retry(once, tries=self.write_tries, sleep_s=self.write_sleep_s)

    def close(self) -> None:
        self.read_db.dispose()
        self.ctx.db.dispose()


def build_state(
    ctx: AppContext,
    *,
    port: int,
    web_dist: Path | None = None,
    launch_key: str | None = None,
) -> ApiState:
    security = SessionSecurity(launch_key or secrets.token_urlsafe(32))
    return ApiState(ctx=ctx, read_db=make_read_engine(ctx.ws.db_path), port=port,
                    security=security, web_dist=web_dist)  # fmt: skip
