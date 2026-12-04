"""ORM schema (spec §7.1). Timestamps are UTC ISO-8601 TEXT; ids are prefixed uuid4 hex."""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


def _fk(target: str) -> ForeignKey:
    return ForeignKey(target, ondelete="RESTRICT")


class Course(Base):
    __tablename__ = "course"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    source_root: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String)


class MediaAsset(Base):
    __tablename__ = "media_asset"
    __table_args__ = (UniqueConstraint("canonical_path", "sha256"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    course_id: Mapped[str | None] = mapped_column(_fk("course.id"))
    canonical_path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    mtime_ns: Mapped[int] = mapped_column(Integer)
    probe_json: Mapped[str] = mapped_column(Text)
    duration_ms: Mapped[int] = mapped_column(Integer)
    audio_stream_index: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[str] = mapped_column(String)


class Job(Base):
    __tablename__ = "job"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    media_id: Mapped[str] = mapped_column(_fk("media_asset.id"))
    mode: Mapped[str] = mapped_column(String)
    source_locale: Mapped[str] = mapped_column(String)
    target_locale: Mapped[str] = mapped_column(String)
    profile_name: Mapped[str] = mapped_column(String)
    profile_snapshot_json: Mapped[str] = mapped_column(Text)
    config_hash: Mapped[str] = mapped_column(String)
    revision: Mapped[int] = mapped_column(Integer)
    parent_job_id: Mapped[str | None] = mapped_column(_fk("job.id"))
    state: Mapped[str] = mapped_column(String)
    desired_state: Mapped[str] = mapped_column(String)
    idempotency_key: Mapped[str | None] = mapped_column(String, unique=True)
    request_hash: Mapped[str] = mapped_column(String)
    priority: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    seq: Mapped[int] = mapped_column(Integer, unique=True)  # queue order; set in before_flush
    progress_done: Mapped[int] = mapped_column(Integer)
    progress_total: Mapped[int] = mapped_column(Integer)
    last_error_code: Mapped[str | None] = mapped_column(String)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)


class Task(Base):
    __tablename__ = "task"
    __table_args__ = (
        UniqueConstraint("job_id", "stage", "unit_key"),
        Index(None, "state", "available_at"),
        Index(None, "job_id"),
        Index(None, "fingerprint"),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True)
    job_id: Mapped[str] = mapped_column(_fk("job.id"))
    stage: Mapped[str] = mapped_column(String)
    engine_id: Mapped[str] = mapped_column(String)
    unit_key: Mapped[str] = mapped_column(String)
    fingerprint: Mapped[str | None] = mapped_column(String)
    state: Mapped[str] = mapped_column(String)
    attempt_count: Mapped[int] = mapped_column(Integer)
    interrupted_count: Mapped[int] = mapped_column(Integer)
    max_attempts: Mapped[int] = mapped_column(Integer)
    priority: Mapped[int] = mapped_column(Integer)
    available_at: Mapped[str] = mapped_column(String)
    last_error_code: Mapped[str | None] = mapped_column(String)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)


class TaskDependency(Base):
    __tablename__ = "task_dependency"
    __table_args__ = (CheckConstraint("task_id != depends_on_task_id", name="no_self_dep"),)
    task_id: Mapped[str] = mapped_column(_fk("task.id"), primary_key=True)
    depends_on_task_id: Mapped[str] = mapped_column(_fk("task.id"), primary_key=True)


class TaskAttempt(Base):
    __tablename__ = "task_attempt"
    __table_args__ = (Index(None, "task_id"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    task_id: Mapped[str] = mapped_column(_fk("task.id"))
    attempt_no: Mapped[int] = mapped_column(Integer)
    worker_session_id: Mapped[str] = mapped_column(String)
    config_effective_json: Mapped[str] = mapped_column(Text)
    started_at: Mapped[str] = mapped_column(String)
    ended_at: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    error_code: Mapped[str | None] = mapped_column(String)
    log_ref: Mapped[str | None] = mapped_column(Text)
    metrics_json: Mapped[str] = mapped_column(Text)


class Artifact(Base):
    __tablename__ = "artifact"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    type: Mapped[str] = mapped_column(String)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    relative_path: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer)
    ext: Mapped[str] = mapped_column(String)
    schema_version: Mapped[int | None] = mapped_column(Integer)
    metadata_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String)
    integrity_status: Mapped[str] = mapped_column(String)


class TaskOutput(Base):
    __tablename__ = "task_output"
    task_id: Mapped[str] = mapped_column(_fk("task.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String, primary_key=True)
    idx: Mapped[int] = mapped_column(Integer, primary_key=True)
    artifact_id: Mapped[str] = mapped_column(_fk("artifact.id"))


class JobEvent(Base):
    __tablename__ = "job_event"
    __table_args__ = (Index(None, "job_id", "id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(_fk("job.id"))
    task_id: Mapped[str | None] = mapped_column(_fk("task.id"))
    event_type: Mapped[str] = mapped_column(String)
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String)


class Chunk(Base):
    """Checkpoint unit of ASR (spec §5.2): ``core`` intervals tile the media without gaps."""

    __tablename__ = "chunk"
    __table_args__ = (UniqueConstraint("job_id", "ordinal"),)
    id: Mapped[str] = mapped_column(String, primary_key=True)
    job_id: Mapped[str] = mapped_column(_fk("job.id"))
    ordinal: Mapped[int] = mapped_column(Integer)
    core_start_ms: Mapped[int] = mapped_column(Integer)
    core_end_ms: Mapped[int] = mapped_column(Integer)
    read_start_ms: Mapped[int] = mapped_column(Integer)
    read_end_ms: Mapped[int] = mapped_column(Integer)
    plan_hash: Mapped[str] = mapped_column(String)
    task_id: Mapped[str] = mapped_column(_fk("task.id"))
    created_at: Mapped[str] = mapped_column(String)


class ReviewIssue(Base):
    """Something a person should look at (spec §5.7). May hold a lesson excerpt: DB only."""

    __tablename__ = "review_issue"
    __table_args__ = (
        UniqueConstraint("job_id", "unit_key", "code", "start_ms"),
        Index(None, "job_id", "status"),
    )
    id: Mapped[str] = mapped_column(String, primary_key=True)
    job_id: Mapped[str] = mapped_column(_fk("job.id"))
    unit_key: Mapped[str] = mapped_column(String)
    code: Mapped[str] = mapped_column(String)
    severity: Mapped[str] = mapped_column(String)
    message: Mapped[str] = mapped_column(Text)
    excerpt: Mapped[str | None] = mapped_column(Text)
    start_ms: Mapped[int | None] = mapped_column(Integer)
    end_ms: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String)
    resolution: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)


class UnitEdit(Base):
    """A person's edit of one unit (ADR 0006 §6): never overwritten by automatic reprocessing.

    Holds lesson text: DB only, never in logs or events."""

    __tablename__ = "unit_edit"
    __table_args__ = (UniqueConstraint("job_id", "unit_id", "field"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(_fk("job.id"))
    unit_id: Mapped[str] = mapped_column(String)
    field: Mapped[str] = mapped_column(String)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String)


class FitBudget(Base):
    """A reduced adaptation budget from an automatic re-fit round (ADR 0007 §3)."""

    __tablename__ = "fit_budget"
    __table_args__ = (UniqueConstraint("job_id", "unit_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("job.id", ondelete="CASCADE"))
    unit_id: Mapped[str] = mapped_column(String)
    round: Mapped[int] = mapped_column(Integer)
    budget_ms: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[str] = mapped_column(String)


@event.listens_for(Session, "before_flush")
def _assign_job_seq(session: Session, _ctx: object, _instances: object) -> None:
    """Number new jobs in insertion order (ADR 0008): ``created_at`` only has millisecond
    precision, so a course created in one go needs this to keep its lesson order."""
    new = [o for o in session.new if isinstance(o, Job) and getattr(o, "seq", None) is None]
    if not new:
        return
    with session.no_autoflush:
        top = session.scalar(select(func.coalesce(func.max(Job.seq), 0))) or 0
    for i, job in enumerate(new, start=1):
        job.seq = top + i
