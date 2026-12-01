"""Alembic environment: runs against the URL set by babelith.infrastructure.db.engine."""

from pathlib import Path

from alembic import context

from babelith.infrastructure.db.engine import make_engine
from babelith.infrastructure.db.models import Base

_url = context.config.get_main_option("sqlalchemy.url")
if _url is None or not _url.startswith("sqlite:///"):
    raise RuntimeError("sqlalchemy.url ausente ou não-SQLite")

_engine = make_engine(Path(_url.removeprefix("sqlite:///")))
with _engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()
_engine.dispose()
