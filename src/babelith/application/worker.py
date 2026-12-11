"""Single worker with stage-oriented scheduling (spec §8.1–8.2, ADR 017/018).

Pick the engine of the highest-priority ready task (FIFO by job), load it once, feed it every
ready task it owns until none is left or the occupancy limit is hit, shut it down, repeat.
"""

from __future__ import annotations

import json
import logging
import os
import random
import shutil
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal, TypeVar

from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from babelith.application import stages as stages_mod
from babelith.application.context import AppContext
from babelith.application.dub_stages import EDITS_PARAM, FIT_PARAM
from babelith.application.edits import batch_edits, batch_fit_budgets, job_fit_budgets
from babelith.application.events import emit_event
from babelith.application.fingerprint import task_fingerprint
from babelith.application.planning import stage_params
from babelith.application.stages import (
    PHANTOMS_PATH,
    STAGE_EXECUTORS,
    STAGE_OUTPUT_ROLES,
    StageContext,
    chunk_of,
    stage_inputs,
)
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
from babelith.asr.transcript import MERGE_ALGO_VERSION
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import new_id, to_iso, utcnow
from babelith.domain.states import DesiredState, JobState, TaskState
from babelith.engines.contracts import EngineDescriptor
from babelith.engines.registry import load_registry, require_engine, require_model
from babelith.engines.supervisor import EngineError, EngineRuntime
from babelith.infrastructure.db.models import Chunk, Job, MediaAsset, Task
from babelith.infrastructure.lock import WorkerLock
from babelith.infrastructure.workspace import workspace_usage_bytes
from babelith.util.canonical import canonical_json
from babelith.util.hashing import sha256_file, sha256_hex

log = logging.getLogger("babelith.worker")
T = TypeVar("T")
_ACTIVE_JOB = (JobState.queued, JobState.running)
# spec §8.2: OOM also unloads the process; the others mean the runtime is dead/unreliable
_RUNTIME_FATAL = {ErrorCode.TIMEOUT, ErrorCode.UNKNOWN, ErrorCode.INVALID_OUTPUT,
                  ErrorCode.CANCELLED, ErrorCode.OOM}  # fmt: skip


@dataclass(frozen=True)
class WorkerSummary:
    tasks_succeeded: int
    tasks_failed: int
    cache_hits: int
    recovery: RecoveryReport
    suspended_disk_full: bool = False
    suspended_reason: Literal["disk", "quota"] | None = None
    stopped_by_request: bool = False


class _QuotaSuspended(Exception):
    """Workspace usage at or above ``workspace_quota_mb`` (ADR 0008 §4): no job fails."""


class _DiskSuspended(Exception):
    """Free space below the minimum after one task already failed with DISK_FULL."""


_DB_RETRIES = 6


_LOAD_PARAMS = ("model", "compute_type", "device", "quantization")


def load_key(desc: EngineDescriptor, params: Mapping[str, Any]) -> str:
    """Batch identity: tasks with the same key can share one loaded runtime (ADR 0004 §8)."""
    if desc.kind != "runtime":
        return desc.engine_id
    load = {k: params.get(k) for k in _LOAD_PARAMS}
    return f"{desc.engine_id}:{sha256_hex(canonical_json(load))[:16]}"


def _urgency(tj: tuple[Task, Job]) -> tuple[int, int, int, str, str]:
    task, job = tj
    return (-job.priority, -task.priority, job.seq, task.unit_key, task.created_at)


def choose_batch(
    ready: Sequence[tuple[Task, Job]], key_of: Callable[[Task, Job], str]
) -> str | None:
    """Key of the most urgent ready task: job priority, task priority, job seq, unit, task."""
    if not ready:
        return None
    return key_of(*min(ready, key=_urgency))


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
        self._disk_low_seen = False
        self._snapshots: dict[str, dict[str, Any]] = {}
        self._yield_from: str | None = None

    # ------------------------------------------------------------------ queue view
    def _ready(self, engine_id: str | None = None) -> list[tuple[Task, Job]]:
        now = self.now()  # one reading: a task readied here must pass the filter below
        now_iso = to_iso(now)
        with self.ctx.session() as s:
            refresh_readiness(s, now)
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
    def _db(self, fn: Callable[[], T]) -> T:
        """Run a short DB step, waiting out 'database is locked' (e.g. a long import)."""
        for i in range(_DB_RETRIES):
            try:
                return fn()
            except OperationalError as e:
                if "locked" not in str(e) or i == _DB_RETRIES - 1:
                    raise
                log.warning("banco ocupado; tentando de novo", extra={"try": i + 1})
                self.sleep(self.poll_s)
        raise AssertionError("unreachable")

    def _disk_low(self) -> bool:
        free_mb = shutil.disk_usage(self.ctx.ws.root).free // (1024 * 1024)
        return free_mb < self.ctx.settings.execution.min_free_disk_mb

    def _check_disk(self) -> None:
        """Let exactly one task fail with an actionable DISK_FULL, then suspend the queue."""
        if not self._disk_low():
            self._disk_low_seen = False
            return
        if self._disk_low_seen:
            raise _DiskSuspended
        self._disk_low_seen = True

    def _recover(self) -> RecoveryReport:
        with self.ctx.session() as s:
            exe = self.ctx.settings.execution
            return recover(s, self.ctx.ws, self.session_id, sample=exe.recovery_verify_sample,
                           max_bytes=exe.recovery_verify_max_mb * 1024 * 1024,
                           rng=self.rng)  # fmt: skip

    # ------------------------------------------------------------------ stop and state
    def _stop_requested(self) -> bool:
        return self.ctx.ws.stop_path.exists()

    def _pause(self, seconds: float) -> None:
        """Sleep in short steps so a stop request is honoured within about a second."""
        deadline = time.monotonic() + seconds
        while not self._stop_requested():
            left = deadline - time.monotonic()
            if left <= 0:
                return
            self.sleep(min(left, 1.0))

    def _write_state(self, suspended_reason: Literal["disk", "quota"] | None) -> None:
        path = self.ctx.ws.worker_state_path
        data = {"pid": os.getpid(), "session": self.session_id,
                "suspended_reason": suspended_reason, "updated_at": to_iso(self.now())}  # fmt: skip
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data), "utf-8")
        os.replace(tmp, path)

    def run(self, until_idle: bool) -> WorkerSummary:
        suspended = False
        stopped = False
        reason: Literal["disk", "quota"] | None = None
        current: Literal["disk", "quota"] | None = None
        ws = self.ctx.ws
        with WorkerLock(ws.lock_path, self.session_id):
            ws.stop_path.unlink(missing_ok=True)  # a request older than this worker is void
            self._write_state(None)
            try:
                report = self._db(self._recover)
                log.info("worker iniciado", extra={"session": self.session_id,
                                                   "recovery": report.__dict__})  # fmt: skip
                idle_sleep = self.poll_s
                while True:
                    if self._stop_requested():
                        stopped = True
                        log.info("worker parado a pedido", extra={"session": self.session_id})
                        break
                    try:
                        ready = self._db(self._ready)
                        if self._yield_from is not None:
                            others = [tj for tj in ready
                                      if self._key_of(*tj) != self._yield_from]  # fmt: skip
                            ready = others or ready
                            self._yield_from = None
                        key = choose_batch(ready, self._key_of)
                        if key is None:
                            if until_idle and not self._db(self._has_pending_work):
                                break
                            self._pause(idle_sleep)
                            idle_sleep = min(idle_sleep * 2, 10.0)
                            continue
                        idle_sleep = self.poll_s
                        self._run_engine_batch(key)
                        if current is not None:
                            current = None
                            self._write_state(None)
                    except _DiskSuspended:
                        suspended, reason = True, "disk"
                        log.warning("fila suspensa: espaço em disco abaixo do mínimo")
                        if current != "disk":
                            current = "disk"
                            self._write_state("disk")
                        if until_idle:
                            break
                        self._pause(30.0)
                    except _QuotaSuspended:
                        reason = "quota"
                        log.warning("fila suspensa: quota do workspace excedida; rode babelith gc")
                        if current != "quota":
                            current = "quota"
                            self._write_state("quota")
                        if until_idle:
                            break
                        self._pause(30.0)
                    except OperationalError as e:  # still locked after retries: keep it up
                        log.warning("banco indisponível; aguardando",
                                    extra={"err": str(e)[:200]})  # fmt: skip
                        self._pause(max(self.poll_s, 1.0))
            finally:
                ws.worker_state_path.unlink(missing_ok=True)
                if stopped:
                    ws.stop_path.unlink(missing_ok=True)
        return WorkerSummary(self._succeeded, self._failed, self._cache_hits, report, suspended,
                             reason, stopped_by_request=stopped)  # fmt: skip

    def _key_of(self, task: Task, job: Job) -> str:
        desc = self.registry.get(task.engine_id)
        if desc is None:
            return task.engine_id
        snap: dict[str, Any] = self._snapshots.get(job.id) or json.loads(job.profile_snapshot_json)
        self._snapshots[job.id] = snap
        return load_key(desc, stage_params(snap, desc.stage))

    def _ready_for(self, key: str) -> list[tuple[Task, Job]]:
        return sorted((tj for tj in self._ready() if self._key_of(*tj) == key), key=_urgency)

    def _check_quota(self, job_id: str) -> None:
        """Once per engine batch (ADR 0008 §4): above the quota nothing starts; above the
        high-water mark the batch runs with a ``quota_high`` event."""
        quota_mb = self.ctx.settings.execution.workspace_quota_mb
        if quota_mb is None:
            return
        used_mb = workspace_usage_bytes(self.ctx.ws) / (1024 * 1024)
        if used_mb >= quota_mb:
            raise _QuotaSuspended
        if used_mb >= quota_mb * self.ctx.settings.execution.workspace_high_water:
            log.warning("workspace perto da quota", extra={"used_mb": round(used_mb),
                                                           "quota_mb": quota_mb})  # fmt: skip
            with self.ctx.session() as s:
                emit_event(s, job_id, "quota_high",
                           {"used_mb": round(used_mb), "quota_mb": quota_mb})  # fmt: skip

    def _run_engine_batch(self, key: str) -> None:
        batch = self._ready_for(key)
        if not batch:
            return
        self._db(lambda: self._check_quota(batch[0][1].id))
        engine_id = batch[0][0].engine_id
        try:
            desc = require_engine(self.registry, engine_id)
        except BabelithError as e:
            for task, _ in batch:
                with self.ctx.session() as s:
                    claim = start_task(s, self.ctx.ws, task.id, self.session_id,
                                       self.ctx.settings.execution, self.now())  # fmt: skip
                    if claim is not None:
                        self._fail(s, claim, e.code, e.message)
            return
        runtime: EngineRuntime | None = None
        occupancy_s = self.ctx.settings.execution.stage_max_occupancy_minutes * 60
        deadline = time.monotonic() + occupancy_s
        ran = False
        try:
            while True:
                ready = self._ready_for(key)
                if not ready or self._stop_requested():  # stop only between tasks
                    break
                # a batch runs at least one task before it may yield: otherwise two batches
                # can hand the turn back and forth without either making progress
                if ran and time.monotonic() >= deadline:
                    # yield only if another batch is waiting; otherwise keep the model loaded
                    if any(self._key_of(*tj) != key for tj in self._ready()):
                        self._yield_from = key  # the next pick must be another batch
                        break
                    deadline = time.monotonic() + occupancy_s
                runtime = self._run_task(ready[0][0].id, desc, runtime)
                ran = True
        finally:
            if runtime is not None:
                self._stop_runtime(runtime)

    # ------------------------------------------------------------------ one task
    def _load_payload(self, desc: EngineDescriptor, job: Job) -> dict[str, Any]:
        snap: dict[str, Any] = json.loads(job.profile_snapshot_json)
        params = stage_params(snap, desc.stage)
        payload: dict[str, Any] = {"behavior": params.get("behavior", {})}
        if desc.models:
            spec, path = require_model(desc, str(params.get("model")), self.ctx.ws.models_dir)
            payload.update(
                model_path=str(path) if path is not None else "", model_id=spec.model_id,
                model_revision=spec.model_revision,
                compute_type=params.get("compute_type"), device=params.get("device"),
                quantization=params.get("quantization"), ctx=params.get("ctx"),
                n_gpu_layers=params.get("n_gpu_layers"),
            )  # fmt: skip
        return payload

    def _start_runtime(self, desc: EngineDescriptor, job: Job) -> EngineRuntime:
        rt = EngineRuntime.start(
            desc, self.ctx.ws, self.ctx.settings.execution, self.session_id,
            self._load_payload(desc, job), repo_root=self.ctx.repo_root,
        )  # fmt: skip
        info = {"engine_id": desc.engine_id, "pid": rt.pid}
        loaded = {**info, "worker_session_id": self.session_id,
                  "model_id": rt.ready_payload.get("model_id"),
                  "load_s": rt.ready_payload.get("load_s")}  # fmt: skip
        with self.ctx.session() as s:
            emit_event(s, job.id, "engine_started", info)
            emit_event(s, job.id, "engine_loaded", loaded)
        return rt

    def _stop_runtime(self, rt: EngineRuntime) -> None:
        try:
            rt.shutdown()
        except EngineError as e:
            log.error("falha ao encerrar runtime", extra={"code": str(e.code), "msg": e.message})

    def _commit(
        self,
        claim: Claim,
        outputs: list[tuple[str, Any, str, str]],
        fp: str,
        metrics: dict[str, Any],
    ) -> bool:
        with self.ctx.session() as s:
            return commit_task(s, self.ctx.ws, claim, outputs, fp, metrics)

    def _fail_in_session(self, claim: Claim, code: ErrorCode, message: str) -> None:
        with self.ctx.session() as s:
            self._fail(s, claim, code, message)

    def _fail(self, s: Any, claim: Claim, code: ErrorCode, message: str) -> None:
        fail_task(s, claim, code, message, self.ctx.settings.execution, self.rng, self.now())
        self._failed += 1

    def _run_task(
        self, task_id: str, desc: EngineDescriptor, runtime: EngineRuntime | None
    ) -> EngineRuntime | None:
        ws = self.ctx.ws
        self._check_disk()
        with self.ctx.session() as s:
            claim = start_task(s, ws, task_id, self.session_id, self.ctx.settings.execution,
                               self.now())  # fmt: skip
        if claim is None:
            return runtime
        try:
            prepared = self._prepare(claim, desc)
        except BabelithError as e:  # a poison task must not take the whole worker down
            code, message = e.code, e.message
            log.error("falha ao preparar a task", extra={"task": task_id, "code": str(code)})
            self._db(lambda: self._fail_in_session(claim, code, message))
            return runtime
        if prepared is None:
            self._cache_hits += 1
            return runtime
        task, job, media, params, ins, chunk, fp = prepared
        return self._execute(claim, desc, runtime, task, job, media, params, ins, chunk, fp)

    def _prepare(self, claim: Claim, desc: EngineDescriptor) -> tuple[Any, ...] | None:
        """Inputs and fingerprint of a claimed task; None when it was satisfied from cache."""
        ws = self.ctx.ws
        with self.ctx.session() as s:
            task = s.get(Task, claim.task_id)
            assert task is not None
            job = s.get(Job, task.job_id)
            assert job is not None
            media = s.get(MediaAsset, job.media_id)
            assert media is not None
            snap: dict[str, Any] = json.loads(job.profile_snapshot_json)
            params = stage_params(snap, task.stage)
            ins = stage_inputs(s, ws, task)
            hashes = {k: sha for k, (_, sha) in ins.items()} or {"source": media.sha256}
            chunk = None
            if task.stage == "asr":
                chunk = chunk_of(s, task)
                hashes["locale"] = job.source_locale
                hashes["chunk"] = (f"{chunk.core_start_ms}-{chunk.core_end_ms}/"
                                   f"{chunk.read_start_ms}-{chunk.read_end_ms}")  # fmt: skip
            if task.stage == "merge_transcript":
                hashes["locale"] = job.source_locale
                hashes["phantoms"] = sha256_file(PHANTOMS_PATH)
                hashes["merge_algo"] = str(MERGE_ALGO_VERSION)
            algo = stages_mod.algo_version(task.stage)
            if algo is not None:
                hashes["algo"] = algo
            if task.stage in ("translate", "build_subtitles"):
                hashes["target"] = job.target_locale
            if task.stage in ("plan_utterances", "adapt", "tts"):
                voice: dict[str, Any] = snap.get("voice") or {}
                hashes["voice"] = f"{voice.get('reference_sha256')}@{voice.get('rate_sps')}"
                hashes["target"] = job.target_locale
            if task.stage in ("adapt", "tts"):
                hashes["unit"] = task.unit_key
            if task.stage == "adapt":
                glossary = snap.get("glossary")
                hashes["glossary"] = str(glossary["content_hash"]) if glossary else "none"
                params[EDITS_PARAM] = batch_edits(s, job, task, ins)
                params[FIT_PARAM] = batch_fit_budgets(s, job, task, ins)
            if task.stage == "fit":
                params[FIT_PARAM] = job_fit_budgets(s, job.id)
            if task.stage == "translate":
                hashes["unit"] = task.unit_key
                hashes["target"] = job.target_locale
                glossary = snap.get("glossary")
                hashes["glossary"] = str(glossary["content_hash"]) if glossary else "none"
            model = snap.get("models", {}).get(desc.stage)
            fp = task_fingerprint(
                task.stage, desc, hashes, params,
                model=(model["model_id"], model["model_revision"]) if model else None,
            )  # fmt: skip
            roles = STAGE_OUTPUT_ROLES.get(task.stage, frozenset())
            if task.stage == "extract_audio":
                stages_mod.ensure_source_unchanged(media)
            if try_cache_hit(s, ws, claim, fp, roles):
                return None
            return task, job, media, params, ins, chunk, fp

    def _execute(
        self,
        claim: Claim,
        desc: EngineDescriptor,
        runtime: EngineRuntime | None,
        task: Task,
        job: Job,
        media: MediaAsset,
        params: dict[str, Any],
        ins: dict[str, tuple[Path, str]],
        chunk: Chunk | None,
        fp: str,
    ) -> EngineRuntime | None:
        ws = self.ctx.ws
        task_id = task.id
        watcher_stop = threading.Event()
        holder: list[EngineRuntime | None] = [runtime]
        watcher = threading.Thread(
            target=self._watch_cancel, args=(job.id, holder, watcher_stop), daemon=True
        )
        watcher.start()
        try:
            if desc.kind == "runtime" and holder[0] is None:
                holder[0] = self._start_runtime(desc, job)
            ctx = StageContext(ws, media, job, task, claim.work_dir,
                               {k: p for k, (p, _) in ins.items()}, params, holder[0],
                               chunk)  # fmt: skip
            t0 = time.perf_counter()
            executor = STAGE_EXECUTORS.get(task.stage)
            if executor is None:
                raise BabelithError(
                    ErrorCode.ENGINE_INCOMPATIBLE, f"estágio sem executor: {task.stage}"
                )
            outcome = executor(ctx)
            metrics = {**outcome.metrics, "wall_s": round(time.perf_counter() - t0, 3)}
            if self._db(lambda: self._commit(claim, outcome.outputs, fp, metrics)):
                self._succeeded += 1
        except BabelithError as e:
            code, message = e.code, e.message
            self._db(lambda: self._fail_in_session(claim, code, message))
            if isinstance(e, EngineError) and e.code in _RUNTIME_FATAL and holder[0] is not None:
                self._stop_runtime(holder[0])
                holder[0] = None
        except Exception as e:  # noqa: BLE001 - never leave a task stuck in running
            log.exception("erro inesperado na task", extra={"task": task_id})
            msg = f"{type(e).__name__}: {e}"
            self._db(lambda: self._fail_in_session(claim, ErrorCode.UNKNOWN, msg))
        finally:
            watcher_stop.set()
            watcher.join(timeout=self.poll_s * 2 + 5)
        return holder[0]

    def _watch_cancel(
        self, job_id: str, holder: list[EngineRuntime | None], stop: threading.Event
    ) -> None:
        """Poll the job's desired_state; once cancelled, kill the runtime as soon as one exists
        (it may still be loading). Never touches a runtime after ``stop`` is set."""
        cancelled = False
        while not stop.wait(self.poll_s):
            if not cancelled:
                try:
                    with self.ctx.session() as s:
                        job = s.get(Job, job_id)
                        cancelled = job is None or job.desired_state == DesiredState.cancelled
                except OperationalError:
                    continue
            rt = holder[0]
            if cancelled and rt is not None and not stop.is_set():
                rt.cancel()
                return
