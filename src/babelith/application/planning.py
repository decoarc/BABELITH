"""Pipeline stages and task DAG planning (spec §5, ADR 0004).

M2: extract_audio → plan_chunks → [detect_language] → asr × chunk → merge_transcript.
M3 (ADR 0005): → segment_sentences → translate × batch → build_subtitles.
M4 (ADR 0006, modes audio/full): → plan_utterances → adapt × batch → tts × batch
→ build_dub_preview (legacy M4 jobs only).
M5 (ADR 0007): … → tts × batch → fit → mix (fit is one task per job).
The per-chunk ``asr`` and per-batch ``translate``/``adapt``/``tts`` tasks do not exist at job
creation: ``plan_chunks`` / ``segment_sentences`` / ``plan_utterances`` create them when they
succeed (``application.expansion``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from babelith.config.settings import Profile, Settings
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import new_id, utcnow_iso
from babelith.domain.states import TaskState
from babelith.engines.contracts import EngineDescriptor
from babelith.engines.registry import require_engine
from babelith.infrastructure.db.models import Job, Task, TaskDependency

CPU_ENGINE = "builtin_cpu"
SUBTITLE_STAGES = ("extract_audio", "asr", "translate")
DUB_STAGES = ("adapt", "tts")
PROFILE_STAGES = (*SUBTITLE_STAGES, *DUB_STAGES)  # stages whose engine the profile chooses


@dataclass(frozen=True)
class StageSpec:
    name: str
    depends_on: tuple[str, ...]
    engine: str  # a PROFILE_STAGES key, or CPU_ENGINE
    params_key: str | None  # profile.params section that shapes the output
    only_auto: bool = False  # only when the source locale is "auto"


PIPELINE_M2: tuple[StageSpec, ...] = (
    StageSpec("extract_audio", (), "extract_audio", None),
    StageSpec("plan_chunks", ("extract_audio",), CPU_ENGINE, "chunking"),
    StageSpec("detect_language", ("extract_audio", "plan_chunks"), "asr", "asr", only_auto=True),
    StageSpec("asr", ("extract_audio", "plan_chunks", "detect_language"), "asr", "asr"),
    StageSpec(
        "merge_transcript", ("extract_audio", "plan_chunks", "detect_language"), CPU_ENGINE, "merge"
    ),  # fmt: skip
)
PIPELINE_M3: tuple[StageSpec, ...] = (
    *PIPELINE_M2,
    StageSpec("segment_sentences", ("merge_transcript",), CPU_ENGINE, "sentences"),
    StageSpec("translate", ("segment_sentences",), "translate", "translate"),
    StageSpec(
        "build_subtitles", ("merge_transcript", "segment_sentences"), CPU_ENGINE, "subtitles"
    ),  # fmt: skip
)
PIPELINE_M4: tuple[StageSpec, ...] = (
    *PIPELINE_M3,
    StageSpec(
        "plan_utterances",
        ("extract_audio", "merge_transcript", "segment_sentences"),
        CPU_ENGINE,
        "utterances",
    ),  # fmt: skip
    StageSpec("adapt", ("plan_utterances",), "adapt", "adapt"),
    StageSpec("tts", ("plan_utterances",), "tts", "tts"),
    StageSpec("build_dub_preview", ("plan_utterances",), CPU_ENGINE, None),
)
PIPELINE_M5: tuple[StageSpec, ...] = (
    *PIPELINE_M3,
    *PIPELINE_M4[len(PIPELINE_M3) : -1],  # plan_utterances, adapt, tts
    StageSpec("fit", ("plan_utterances",), CPU_ENGINE, "fit"),
    StageSpec("mix", ("plan_utterances",), CPU_ENGINE, "mix"),
)
# every stage, for lookups (build_dub_preview: M4 jobs); a job plans ``pipeline_for(mode)``
PIPELINE = (*PIPELINE_M5, PIPELINE_M4[-1])
SPECS = {s.name: s for s in PIPELINE}
STAGE_ORDER = {s.name: i for i, s in enumerate(PIPELINE)}
DYNAMIC_STAGES = frozenset({"asr", "translate", "adapt", "tts"})  # created by expansion


def is_dub_mode(mode: str) -> bool:
    return mode != "subtitles"


def pipeline_for(mode: str) -> tuple[StageSpec, ...]:
    return PIPELINE_M5 if is_dub_mode(mode) else PIPELINE_M3


def profile_stages(mode: str) -> tuple[str, ...]:
    return PROFILE_STAGES if is_dub_mode(mode) else SUBTITLE_STAGES


def stage_params(snapshot: Mapping[str, Any], stage: str) -> dict[str, Any]:
    """Profile params that shape ``stage`` (part of its fingerprint)."""
    spec = SPECS.get(stage)
    if spec is None or spec.params_key is None:
        return {}
    params: dict[str, Any] = snapshot.get("profile", {}).get("params", {})
    return dict(params.get(spec.params_key, {}))


def resolve_engines(
    profile: Profile, registry: dict[str, EngineDescriptor], mode: str = "subtitles"
) -> dict[str, EngineDescriptor]:
    """Engines of the stages ``mode`` runs: a subtitle job needs no adapt/tts engine."""
    out: dict[str, EngineDescriptor] = {}
    for stage in profile_stages(mode):
        engine_id = profile.stages.get(stage)
        if engine_id is None:
            raise BabelithError(
                ErrorCode.INVALID_INPUT, f"perfil {profile.name!r} sem engine para {stage}"
            )
        desc = require_engine(registry, engine_id)
        if desc.stage != stage:
            raise BabelithError(
                ErrorCode.ENGINE_INCOMPATIBLE,
                f"engine {engine_id!r} é do estágio {desc.stage}, não {stage}",
            )
        out[stage] = desc
    out[CPU_ENGINE] = require_engine(registry, CPU_ENGINE)
    return out


def new_task(
    job: Job, stage: str, engine_id: str, unit_key: str, settings_max_attempts: int,
    state: TaskState, priority: int = 0,
) -> Task:  # fmt: skip
    now = utcnow_iso()
    return Task(
        id=new_id("tsk"), job_id=job.id, stage=stage, engine_id=engine_id, unit_key=unit_key,
        fingerprint=None, state=state, attempt_count=0, interrupted_count=0,
        max_attempts=settings_max_attempts, priority=priority, available_at=now,
        last_error_code=None, last_error=None, created_at=now, updated_at=now,
    )  # fmt: skip


def plan_tasks(
    session: Session,
    job: Job,
    engines: dict[str, EngineDescriptor],
    settings: Settings,
) -> list[Task]:
    auto = job.source_locale == "auto"
    pipeline = pipeline_for(job.mode)
    by_stage: dict[str, Task] = {}
    for spec in pipeline:
        if spec.name in DYNAMIC_STAGES or (spec.only_auto and not auto):
            continue
        state = TaskState.pending if spec.depends_on else TaskState.ready
        t = new_task(job, spec.name, engines[spec.engine].engine_id, "full",
                     settings.execution.max_attempts, state)  # fmt: skip
        session.add(t)
        by_stage[spec.name] = t
    session.flush()
    for spec in pipeline:
        if spec.name not in by_stage:
            continue
        for dep in spec.depends_on:
            if dep in by_stage:
                session.add(
                    TaskDependency(
                        task_id=by_stage[spec.name].id, depends_on_task_id=by_stage[dep].id
                    )  # fmt: skip
                )
    session.flush()
    return list(by_stage.values())
