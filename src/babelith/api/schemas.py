"""Pydantic contracts of the API v1 (exported to ``web/src/api/openapi.json``)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class WorkerOut(BaseModel):
    status: Literal["stopped", "starting", "running", "stopping", "external"]
    pid: int | None
    suspended_reason: str | None
    last_exit_code: int | None


# ---------------------------------------------------------------- system
class IssueCounts(BaseModel):
    blocker: int
    warning: int


class SummaryOut(BaseModel):
    jobs_by_state: dict[str, int]
    media_count: int
    media_hours: float
    workspace_bytes: int
    quota_bytes: int | None
    open_issues: IssueCounts


class CheckOut(BaseModel):
    id: str
    status: Literal["PASS", "WARN", "FAIL", "NOT_RUN"]
    code: str | None
    message: str


class DoctorOut(BaseModel):
    overall: Literal["PASS", "WARN", "FAIL", "NOT_RUN"]
    created_at: datetime
    checks: list[CheckOut]


# ---------------------------------------------------------------- catalogs
class MissingEngine(BaseModel):
    stage: str
    engine_id: str
    message: str


class ProfileOut(BaseModel):
    name: str
    stages: dict[str, str]
    missing: list[MissingEngine]
    modes: list[Literal["subtitles", "audio", "full"]]


class VoiceOut(BaseModel):
    id: str
    label: str
    locale: str
    calibrated: bool


# ---------------------------------------------------------------- courses and media
class CourseItem(BaseModel):
    id: str
    title: str
    media: int
    jobs: int
    duration_ms: int


class CourseRowOut(BaseModel):
    media_id: str
    path: str
    duration_ms: int
    job_id: str | None
    state: str | None
    priority: int | None
    progress: tuple[int, int] | None
    blockers_open: int
    warnings_open: int
    accepted: int
    export_ready: bool
    last_error_code: str | None


class CourseProblemOut(BaseModel):
    job_id: str
    code: str
    detail: str


class CourseOut(BaseModel):
    course_id: str
    title: str
    total_duration_ms: int
    rows: list[CourseRowOut]
    counts: dict[str, int]
    problems: list[CourseProblemOut]


class StreamOut(BaseModel):
    index: int
    codec_type: str | None
    codec_name: str | None
    channels: int | None = None
    language: str | None = None


class MediaOut(BaseModel):
    id: str
    course_id: str | None
    name: str
    rel_path: str
    duration_ms: int
    size: int
    created_at: str
    streams: list[StreamOut]


# ---------------------------------------------------------------- jobs
class Progress(BaseModel):
    """Tasks done over total tasks; ``total`` is None while no task exists yet."""

    done: int
    total: int | None


class StageOut(BaseModel):
    stage: str
    done: int
    total: int
    running: int
    failed: int


class JobItem(BaseModel):
    id: str
    media_id: str
    media_name: str
    course_id: str | None
    state: str
    desired_state: str
    mode: str
    priority: int
    source_locale: str
    target_locale: str
    profile: str
    progress: Progress
    last_error_code: str | None
    created_at: str


class TaskOut(BaseModel):
    id: str
    stage: str
    unit_key: str
    engine_id: str
    state: str
    attempts: int
    last_error_code: str | None
    last_error: str | None


class JobOut(JobItem):
    last_error: str | None
    updated_at: str
    issues_open: int
    stages: list[StageOut]
    tasks: list[TaskOut]


class JobCreate(BaseModel):
    media_id: str | None = None
    course_id: str | None = None
    source_locale: str
    target_locale: str = "pt-BR"
    mode: Literal["subtitles", "audio", "full"]
    profile: str
    voice_id: str | None = None
    glossary_id: str | None = None
    priority: int = Field(default=0, ge=-100, le=100)


class JobCreateItem(BaseModel):
    media_id: str
    job_id: str | None
    status: Literal["created", "existing", "failed"]
    error_code: str | None = None
    message: str | None = None


class JobCreateOut(BaseModel):
    items: list[JobCreateItem]


class PriorityIn(BaseModel):
    priority: int = Field(ge=-100, le=100)


class IssueOut(BaseModel):
    id: str
    unit_key: str
    code: str
    severity: str
    message: str
    excerpt: str | None
    start_ms: int | None
    end_ms: int | None
    status: str
    resolution: str | None


class AcceptIn(BaseModel):
    reason: str = Field(max_length=500)

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("informe o motivo")
        return v


# ---------------------------------------------------------------- import and export
class ImportRootIn(BaseModel):
    path: str = Field(max_length=4096)


class ImportRootOut(BaseModel):
    index: int
    path: str
    exists: bool


class BrowseMedia(BaseModel):
    name: str
    size: int


class BrowseOut(BaseModel):
    rel: str
    dirs: list[str]
    media: list[BrowseMedia]


class ImportIn(BaseModel):
    root_index: int
    rel: str = ""
    recursive: bool = True


class PreviewItem(BaseModel):
    rel_path: str
    size: int


class PreviewOut(BaseModel):
    items: list[PreviewItem]
    total: int


class ImportItemOut(BaseModel):
    rel_path: str
    status: Literal["imported", "existing", "failed"]
    media_id: str | None
    error_code: str | None
    message: str | None


class ImportResultOut(BaseModel):
    course_id: str | None
    items: list[ImportItemOut]


class ExportIn(BaseModel):
    format: Literal["srt", "vtt", "all"] = "all"


class ExportResultOut(BaseModel):
    job_id: str
    files: list[str]
    manifest: str | None
    dropped: list[str]
    warnings: list[str]
    missing_units: int


class ExistingExportsOut(BaseModel):
    directory: str
    files: list[str]


class OperationError(BaseModel):
    code: str
    message: str


class OperationOut(BaseModel):
    id: str
    kind: Literal["import", "export"]
    state: Literal["running", "succeeded", "failed"]
    done: int
    total: int | None
    result: ImportResultOut | ExportResultOut | None
    error: OperationError | None
    started_at: str
    finished_at: str | None


class OperationRef(BaseModel):
    operation_id: str
