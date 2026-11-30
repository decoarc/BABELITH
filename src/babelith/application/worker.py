"""Single worker with stage-oriented scheduling (spec §8.1–8.2, ADR 017/018).

Pick the engine of the highest-priority ready task (FIFO by job), load it once, feed it every
ready task it owns until none is left or the occupancy limit is hit, shut it down, repeat.
"""

from __future__ import annotations

import json
import logging
import random
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select

from babelith.application.context import AppContext
from babelith.application.events import emit_event
from babelith.application.fingerprint import task_fingerprint
from babelith.application.stages import STAGE_EXECUTORS, StageContext, stage_inputs
from babelith.application.tasks import (
    Claim,
    RecoveryReport,
    commit_task,
    fail_task,
    recover,
    refresh_readiness,
    start_task,
    try_cache_hit,
    update_job_completion,
)
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import new_id, to_iso, utcnow
from babelith.domain.states import DesiredState, JobState, TaskState
from babelith.engines.contracts import EngineDescriptor
from babelith.engines.registry import load_registry, require_engine
from babelith.engines.supervisor import EngineError, EngineRuntime
from babelith.infrastructure.db.models import Job, MediaAsset, Task
from babelith.infrastructure.lock import WorkerLock

log = logging.getLogger("babelith.worker")
_ACTIVE_JOB = (JobState.queued, JobState.running)
_RUNTIME_FATAL = {ErrorCode.TIMEOUT, ErrorCode.UNKNOWN, ErrorCode.INVALID_OUTPUT,
                  ErrorCode.CANCELLED}  # fmt: skip


@dataclass(frozen=True)
class WorkerSummary:
    tasks_succeeded: int
    tasks_failed: int
    cache_hits: int
    recovery: RecoveryReport


def choose_engine(ready: Sequence[tuple[Task, Job]]) -> str | None:
    """Engine of the most urgent ready task: priority desc, then job FIFO, then task FIFO."""
    if not ready:
        return None
    task, _ = min(ready, key=lambda tj: (-tj[0].priority, tj[1].created_at, tj[0].created_at))
    return task.engine_id


class Worker:
    def __init__(
        self,
        ctx: AppContext,
        *,
        poll_s: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = utcnow,
        rng: random.Random | None = None,
    ) -> None:
        self.ctx = ctx
        self.poll_s = poll_s
        self.sleep = sleep
        self.now = now
        self.rng = rng or random.Random()
        self.session_id = new_id("wks")
        self.registry: dict[str, EngineDescriptor] = load_registry(ctx.engines_path)
        self._succeeded = 0
        self._failed = 0
        self._cache_hits = 0

    # ------------------------------------------------------------------ queue view
    def _ready(self, engine_id: str | None = None) -> list[tuple[Task, Job]]:
        now_iso = to_iso(self.now())
        with self.ctx.session() as s:
            refresh_readiness(s, self.now())
            for job in s.scalars(
                select(Job).where(Job.state.in_([JobState.pausing, JobState.cancelling]))
            ).all():
                update_job_completion(s, job.id)
            q = (
                select(Task, Job)
                .join(Job, Job.id == Task.job_id)
                .where(
                    Task.state == TaskState.ready,
                    Task.available_at <= now_iso,
                    Job.desired_state == DesiredState.active,
                    Job.state.in_(list(_ACTIVE_JOB)),
                )
            )
            if engine_id is not None:
                q = q.where(Task.engine_id == engine_id)
            return [(t, j) for t, j in s.execute(q).all()]

    def _has_pending_work(self) -> bool:
        horizon = to_iso(self.now() + timedelta(seconds=60))
        with self.ctx.session() as s:
            q = (
                select(Task.id)
                .join(Job, Job.id == Task.job_id)
                .where(
                    Job.desired_state == DesiredState.active,
                    Job.state.in_(list(_ACTIVE_JOB)),
                    (Task.state == TaskState.running)
                    | ((Task.state == TaskState.retry_wait) & (Task.available_at <= horizon)),
                )
            )
            return s.scalars(q).first() is not None

    # ------------------------------------------------------------------ main loop
    def run(self, until_idle: bool) -> WorkerSummary:
        with WorkerLock(self.ctx.ws.lock_path, self.session_id):
            with self.ctx.session() as s:
                report = recover(s, self.ctx.ws, self.session_id)
            log.info("worker iniciado", extra={"session": self.session_id,
                                               "recovery": report.__dict__})  # fmt: skip
            idle_sleep = self.poll_s
            while True:
                engine_id = choose_engine(self._ready())
                if engine_id is None:
                    if until_idle and not self._has_pending_work():
                        break
                    self.sleep(idle_sleep)
                    idle_sleep = min(idle_sleep * 2, 10.0)
                    continue
                idle_sleep = self.poll_s
                self._run_engine_batch(engine_id)
        return WorkerSummary(self._succeeded, self._failed, self._cache_hits, report)

    def _run_engine_batch(self, engine_id: str) -> None:
        try:
            desc = require_engine(self.registry, engine_id)
        except BabelithError as e:
            for task, _ in self._ready(engine_id):
                with self.ctx.session() as s:
                    claim = start_task(s, self.ctx.ws, task.id, self.session_id,
                                       self.ctx.settings.execution, self.now())  # fmt: skip
                    if claim is not None:
                        self._fail(s, claim, e.code, e.message)
            return
        runtime: EngineRuntime | None = None
        deadline = time.monotonic() + self.ctx.settings.execution.stage_max_occupancy_minutes * 60
        try:
            while time.monotonic() < deadline:
                ready = self._ready(engine_id)
                if not ready:
                    break
                runtime = self._run_task(ready[0][0].id, desc, runtime)
        finally:
            if runtime is not None:
                self._stop_runtime(runtime)

    # ------------------------------------------------------------------ one task
    def _start_runtime(self, desc: EngineDescriptor, job: Job) -> EngineRuntime:
        snap: dict[str, Any] = json.loads(job.profile_snapshot_json)
        params = snap.get("profile", {}).get("params", {}).get(desc.stage, {})
        rt = EngineRuntime.start(
            desc, self.ctx.ws, self.ctx.settings.execution, self.session_id,
            {"behavior": params.get("behavior", {})}, repo_root=self.ctx.repo_root,
        )  # fmt: skip
        with self.ctx.session() as s:
            emit_event(s, job.id, "engine_started", {"engine_id": desc.engine_id, "pid": rt.pid})
        return rt

    def _stop_runtime(self, rt: EngineRuntime) -> None:
        try:
            rt.shutdown()
        except EngineError as e:
            log.error("falha ao encerrar runtime", extra={"code": str(e.code), "msg": e.message})

    def _fail(self, s: Any, claim: Claim, code: ErrorCode, message: str) -> None:
        fail_task(s, claim, code, message, self.ctx.settings.execution, self.rng, self.now())
        self._failed += 1

    def _run_task(
        self, task_id: str, desc: EngineDescriptor, runtime: EngineRuntime | None
    ) -> EngineRuntime | None:
        ws = self.ctx.ws
        with self.ctx.session() as s:
            claim = start_task(s, ws, task_id, self.session_id, self.ctx.settings.execution,
                               self.now())  # fmt: skip
            if claim is None:
                return runtime
            task = s.get(Task, task_id)
            assert task is not None
            job = s.get(Job, task.job_id)
            assert job is not None
            media = s.get(MediaAsset, job.media_id)
            assert media is not None
            snap: dict[str, Any] = json.loads(job.profile_snapshot_json)
            params: dict[str, Any] = snap.get("profile", {}).get("params", {}).get(task.stage, {})
            ins = stage_inputs(s, ws, task)
            hashes = {k: sha for k, (_, sha) in ins.items()} or {"source": media.sha256}
            if task.stage == "asr":
                hashes["locale"] = job.source_locale
            fp = task_fingerprint(task.stage, desc, hashes, params)
            if try_cache_hit(s, ws, claim, fp):
                self._cache_hits += 1
                return runtime
        watcher_stop = threading.Event()
        holder: list[EngineRuntime | None] = [runtime]
        threading.Thread(
            target=self._watch_cancel, args=(job.id, holder, watcher_stop), daemon=True
        ).start()
        try:
            if desc.kind == "runtime" and holder[0] is None:
                holder[0] = self._start_runtime(desc, job)
            ctx = StageContext(ws, media, job, task, claim.work_dir,
                               {k: p for k, (p, _) in ins.items()}, params, holder[0])  # fmt: skip
            t0 = time.perf_counter()
            outcome = STAGE_EXECUTORS[task.stage](ctx)
            metrics = {**outcome.metrics, "wall_s": round(time.perf_counter() - t0, 3)}
            with self.ctx.session() as s:
                if commit_task(s, ws, claim, outcome.outputs, fp, metrics):
                    self._succeeded += 1
        except BabelithError as e:
            with self.ctx.session() as s:
                self._fail(s, claim, e.code, e.message)
            if isinstance(e, EngineError) and e.code in _RUNTIME_FATAL and holder[0] is not None:
                self._stop_runtime(holder[0])
                holder[0] = None
        except Exception as e:  # noqa: BLE001 - never leave a task stuck in running
            log.exception("erro inesperado na task", extra={"task": task_id})
            with self.ctx.session() as s:
                self._fail(s, claim, ErrorCode.UNKNOWN, f"{type(e).__name__}: {e}")
        finally:
            watcher_stop.set()
        return holder[0]

    def _watch_cancel(
        self, job_id: str, holder: list[EngineRuntime | None], stop: threading.Event
    ) -> None:
        while not stop.wait(self.poll_s):
            with self.ctx.session() as s:
                job = s.get(Job, job_id)
                cancelled = job is None or job.desired_state == DesiredState.cancelled
            if cancelled:
                rt = holder[0]
                if rt is not None:
                    rt.cancel()
                return
