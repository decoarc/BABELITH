"""Pipeline stages and task DAG planning. M1 plans extract_audio → asr for every mode."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from babelith.config.settings import Profile, Settings
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import new_id, utcnow_iso
from babelith.domain.states import TaskState
from babelith.engines.contracts import EngineDescriptor
from babelith.engines.registry import require_engine
from babelith.infrastructure.db.models import Job, Task, TaskDependency


@dataclass(frozen=True)
class StageSpec:
    name: str
    depends_on: tuple[str, ...]


PIPELINE_M1: tuple[StageSpec, ...] = (
    StageSpec("extract_audio", depends_on=()),
    StageSpec("asr", depends_on=("extract_audio",)),
)
STAGE_ORDER = {s.name: i for i, s in enumerate(PIPELINE_M1)}


def resolve_engines(
    profile: Profile, registry: dict[str, EngineDescriptor]
) -> dict[str, EngineDescriptor]:
    out: dict[str, EngineDescriptor] = {}
    for spec in PIPELINE_M1:
        engine_id = profile.stages.get(spec.name)
        if engine_id is None:
            raise BabelithError(
                ErrorCode.INVALID_INPUT, f"perfil {profile.name!r} sem engine para {spec.name}"
            )
        desc = require_engine(registry, engine_id)
        if desc.stage != spec.name:
            raise BabelithError(
                ErrorCode.ENGINE_INCOMPATIBLE,
                f"engine {engine_id!r} é do estágio {desc.stage}, não {spec.name}",
            )
        out[spec.name] = desc
    return out


def plan_tasks(
    session: Session,
    job: Job,
    engines: dict[str, EngineDescriptor],
    settings: Settings,
) -> list[Task]:
    now = utcnow_iso()
    by_stage: dict[str, Task] = {}
    for spec in PIPELINE_M1:
        t = Task(
            id=new_id("tsk"), job_id=job.id, stage=spec.name,
            engine_id=engines[spec.name].engine_id, unit_key="full", fingerprint=None,
            state=TaskState.pending if spec.depends_on else TaskState.ready,
            attempt_count=0, interrupted_count=0, max_attempts=settings.execution.max_attempts,
            priority=0, available_at=now, last_error_code=None, last_error=None,
            created_at=now, updated_at=now,
        )  # fmt: skip
        session.add(t)
        by_stage[spec.name] = t
    session.flush()
    for spec in PIPELINE_M1:
        for dep in spec.depends_on:
            session.add(
                TaskDependency(task_id=by_stage[spec.name].id, depends_on_task_id=by_stage[dep].id)
            )
    session.flush()
    return list(by_stage.values())
