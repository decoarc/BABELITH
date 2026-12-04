"""Global settings (spec §9) and processing profiles (spec §6.2)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from babelith.domain.errors import BabelithError, ErrorCode
from babelith.infrastructure.workspace import Workspace


class ExecutionSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offline: bool = True
    gpu_concurrency: Literal[1] = 1
    allow_cpu_fallback: bool = False
    allow_remote_providers: Literal[False] = False
    max_attempts: int = Field(default=3, ge=1, le=10)
    engine_heartbeat_seconds: float = Field(default=10, gt=0)
    engine_stall_timeout_seconds: float = Field(default=300, gt=0)
    stage_max_occupancy_minutes: float = Field(default=30, gt=0)
    cpu_task_concurrency: int = Field(default=2, ge=1)  # reserved: the worker is sequential
    min_free_disk_mb: int = Field(default=2048, ge=0)
    # ADR 0008 §4–6
    workspace_quota_mb: int | None = Field(default=None, ge=1)
    workspace_high_water: float = Field(default=0.9, gt=0, le=1)
    recovery_verify_sample: float = Field(default=0.02, ge=0, le=1)
    recovery_verify_max_mb: int = Field(default=2048, ge=0)
    gc_safety_hours: float = Field(default=24, ge=0)
    failed_tmp_retention_days: float = Field(default=7, ge=0)


class UiSettings(BaseModel):
    """Local UI (ADR 0009 §4, §5, §9)."""

    model_config = ConfigDict(extra="forbid")

    port: int = Field(default=8765, ge=1024, le=65535)
    autostart_worker: bool = True
    worker_stop_timeout_s: float = Field(default=120, gt=0)
    import_roots: list[str] = Field(default_factory=lambda: [])


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    execution: ExecutionSettings = Field(default_factory=ExecutionSettings)
    ui: UiSettings = Field(default_factory=UiSettings)


def load_settings(ws: Workspace) -> Settings:
    path = ws.root / "config.yaml"
    if not path.exists():
        return Settings()
    data: Any = yaml.safe_load(path.read_text("utf-8")) or {}
    return Settings.model_validate(data)


def save_settings(ws: Workspace, settings: Settings) -> None:
    """Write ``<ws>/config.yaml`` atomically (tmp file + ``os.replace``)."""
    path = ws.root / "config.yaml"
    tmp = path.with_name(path.name + ".tmp")
    data = settings.model_dump(mode="json")
    text = str(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))  # pyright: ignore[reportUnknownMemberType]
    tmp.write_text(text, "utf-8")
    os.replace(tmp, path)


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    name: str
    stages: dict[str, str]
    params: dict[str, dict[str, Any]] = Field(default_factory=dict)


def load_profile(name: str, profiles_dir: Path) -> Profile:
    path = profiles_dir / f"{name}.yaml"
    if not name.replace("-", "").replace("_", "").isalnum() or not path.is_file():
        raise BabelithError(ErrorCode.INVALID_INPUT, f"perfil desconhecido: {name!r}")
    data: Any = yaml.safe_load(path.read_text("utf-8"))
    profile = Profile.model_validate(data)
    if profile.name != name:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"perfil {path} declara name={profile.name!r}")
    return profile
