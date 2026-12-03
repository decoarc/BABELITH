# M6 — Lote e resiliência Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** process a whole course unattended: batch job creation, job priority, workspace quota, a safe GC, sampled integrity checks, a per-course structural QA report, and a course-level fault-injection suite (kills in ASR/TTS/commit, disk, quota, OOM, changed source, cancel, offline).

**Architecture:** the worker stays sequential (ADR 0008 §1). New core modules `application/courses.py` (batch creation + report), `application/gc.py` (plan/apply/verify) and `util/faults.py` (test-only crash points). One migration adds `job.priority` and `job.seq`. Three CLI groups/commands: `jobs priority`, `gc`, `courses`. The gate runner (`bench/m6_gate.py`, `scripts/m6/gate_run.ps1`) drives a real ≥3 h course in the user's terminal.

**Tech Stack:** core only (SQLAlchemy/Alembic, Typer, pytest). No new dependency, runtime or model.

**Spec:** `docs/SPEC.md` §8, §9, §13 (M6, AC-01, AC-03, AC-06, AC-07, AC-09), §14 (fault injection), §15. Design: `docs/adr/0008-m6-batch-resilience.md` (approved 2026-12-03, option A). Prior: ADR 0003 (§2, §5, §7, §8 deferred items).

## Global Constraints

- Verification without `rtk`, trust the exit code: `uv run pytest -m "ffmpeg or not ffmpeg"`, `uv run ruff check`, `uv run ruff format --check`, `uv run pyright`.
- CLI messages in PT-BR; code, comments and commits in English.
- CLI exit codes: 0 ok, 2 invalid input, 3 dependency, 4 failed/needs intervention, 5 conflict/incompatible state.
- Logs, events and CLI output never contain lesson text (`redact()`); codes and ids only.
- FFmpeg: argument list, `-nostdin`, `-n`, never `-y`. Originals are never written.
- GC never touches `exports/`, `voices/`, `models/`, `db/`, `logs/`, originals, or anything referenced by any job in any state. When a reference cannot be proven absent, the file stays.
- Fault hooks are inert unless `BABELITH_FAULT_CRASH_AT` is set.
- `cpu_task_concurrency` stays without effect (documented as reserved).
- Settings defaults (ADR 0008): `workspace_quota_mb=None`, `workspace_high_water=0.9`, `recovery_verify_sample=0.02`, `recovery_verify_max_mb=2048`, `gc_safety_hours=24`, `failed_tmp_retention_days=7`. Priority range −100..100.
- GPU, real models and the ≥3 h course run only in the user's terminal; tests use the `fake` profile.

## Review Focus

1. A course where one media cannot get a job (unsupported language, missing voice) → the others are created, the failure is listed per item, exit 4 (Task 2).
2. An artifact that becomes referenced between `gc` plan and `--apply` → it is kept; `apply_gc` re-checks every item (Task 5).
3. A quota already exceeded when the worker starts → suspends before the first task, zero jobs `failed`, `--until-idle` exits with `suspended_reason="quota"` (Task 3).
4. Course file names with mixed case, Unicode and numbers (`Aula 2`, `aula 10`, `Introdução`, `02`) → deterministic natural order (Task 2).
5. `recovery_verify_sample=0` → no terminal-job artifact is hashed; `recovery_verify_max_mb` caps the bytes hashed (Task 4).

---

### Task 1: Job priority and course-order sequence

**Files:**
- Create: `src/babelith/infrastructure/db/migrations/versions/0005_job_priority.py`
- Modify: `src/babelith/infrastructure/db/models.py` (`Job`), `src/babelith/application/jobs.py` (`JobRequest`, `create_job`, `list_jobs`, new `set_job_priority`), `src/babelith/application/worker.py` (`_urgency`), `src/babelith/cli/jobs_cmd.py` (`create --priority`, new `priority`, `list`)
- Test: `tests/integration/test_jobs.py`, `tests/integration/test_worker.py`, `tests/integration/test_cli_jobs.py`, `tests/integration/test_db.py`

**Interfaces:**
- Produces: `Job.priority: int` (default 0), `Job.seq: int` (unique, monotonic: `max(seq)+1` at creation); `JobRequest.priority: int = 0` (excluded from `_request_hash` when 0, like the other defaults); `set_job_priority(session, job_id: str, priority: int) -> Job`; `PRIORITY_MIN = -100`, `PRIORITY_MAX = 100` in `application/jobs.py`; `_urgency(tj) -> tuple[int, int, int, str, str]` = `(-job.priority, -task.priority, job.seq, task.unit_key, task.created_at)`; `list_jobs` rows gain `"priority"`.

- [ ] **Step 1: Failing tests**
  - `test_db.py::test_migration_0005_backfills_seq_in_creation_order`: upgrade a DB at 0004 holding three jobs with `created_at` t1<t2<t3 → `seq` is 1,2,3 and `priority` 0.
  - `test_jobs.py::test_seq_is_monotonic_even_within_one_millisecond`: create 5 jobs with a frozen clock → `seq` strictly increasing.
  - `test_jobs.py::test_set_job_priority_validates_range`: 101 and −101 raise `BabelithError(INVALID_INPUT)`; 50 is stored; a terminal job still accepts it (no-op for scheduling).
  - `test_worker.py::test_job_priority_beats_fifo`: two queued fake jobs A (older) and B with `priority=10` → B's first task runs first (`TaskAttempt.started_at` order).
  - `test_worker.py::test_seq_breaks_created_at_ties`: two jobs with identical `created_at` → lower `seq` first.
  - `test_cli_jobs.py::test_jobs_priority_command`: `jobs priority <id> 7 --json` → exit 0, `{"id", "priority": 7}`; `jobs priority <id> 500` → exit 2; unknown id → exit 2; `jobs list --json` includes `priority`.
- [ ] **Step 2:** run `uv run pytest tests/integration/test_db.py tests/integration/test_jobs.py tests/integration/test_worker.py tests/integration/test_cli_jobs.py -k "priority or seq or 0005"` → FAIL.
- [ ] **Step 3: Implement.** Migration `0005` (down_revision `0004`): add `priority INTEGER NOT NULL DEFAULT 0` and `seq INTEGER` (backfill by `created_at, id`, then NOT NULL + unique index `ux_job_seq`), with a `downgrade`. `create_job` assigns `seq` inside the same transaction (the `BEGIN IMMEDIATE` of ADR 0003 §10 serializes it). `jobs create --priority N` (Typer `min=-100, max=100`). `jobs priority <job_id> <n> [--json]` prints `prioridade de <id>: <n>`. Changing priority never touches running tasks.
- [ ] **Step 4:** rerun Step 2 command → PASS; then the full suite.
- [ ] **Step 5: Commit** `feat(jobs): job priority and creation sequence for queue order`

### Task 2: Batch job creation for a course

**Files:**
- Create: `src/babelith/application/courses.py`, `src/babelith/util/natsort.py`
- Modify: `src/babelith/cli/jobs_cmd.py` (`create --course`)
- Test: `tests/unit/test_natsort.py`, `tests/integration/test_courses.py`, `tests/integration/test_cli_jobs.py`

**Interfaces:**
- Consumes: `create_job`, `JobRequest` (Task 1 fields).
- Produces:
  - `natural_key(name: str) -> tuple[tuple[int, int | str], ...]` — casefolded (`str.casefold` after NFC), digit runs as ints; ties broken by the raw string.
  - `@dataclass CourseJobItem: media_id: str; path: str; status: Literal["created", "existing", "failed"]; job_id: str | None; error_code: str | None; message: str | None`
  - `create_course_jobs(session, course_id: str, template: JobRequest, profiles_dir, registry, settings, *, models_root, voices_dir, commit: Callable[[], None]) -> list[CourseJobItem]` — `template.media_id` is ignored; media ordered by `natural_key` of the path relative to `course.source_root` (per path component); idempotency key per item = `f"course:{course_id}:{media_id}:{request_hash}"` where `request_hash` is the hash of the per-media request; `commit()` after each item; an item's `BabelithError` becomes `failed` without aborting.
  - `course_media(session, course_id: str) -> list[MediaAsset]` in natural order (reused by Task 6).

- [ ] **Step 1: Failing tests**
  - `test_natsort.py::test_natural_order`: `["aula 10.mp4", "Aula 2.mp4", "Introdução.mp4", "02 b.mp4", "02 a.mp4"]` sorts to `["02 a.mp4", "02 b.mp4", "Aula 2.mp4", "aula 10.mp4", "Introdução.mp4"]`; `natural_key("Ação")` == `natural_key("Ação")` for NFC vs NFD input.
  - `test_courses.py::test_create_course_jobs_in_natural_order`: course with media `10.mp4`, `2.mp4`, `1.mp4` → items in order 1, 2, 10, all `created`, their `seq` increasing in that order.
  - `test_courses.py::test_rerun_creates_only_new_media`: run, import one more media, run again → old items `existing` (same job ids), new one `created`.
  - `test_courses.py::test_one_media_failing_does_not_abort`: a template `--voice` missing for … use a media whose language check fails (fake registry engine without the locale) or monkeypatch `create_job` to raise `BabelithError(UNSUPPORTED_LANGUAGE)` for one media → that item `failed` with `error_code`, the others `created`.
  - `test_courses.py::test_unknown_course_is_invalid_input`.
  - `test_cli_jobs.py::test_jobs_create_course`: `jobs create --course <id> --target pt-BR --profile fake --json` → exit 0 and `{"course_id", "items": [...]}`; `--course` with `--media` → exit 2; `--course` with `--idempotency-key` → exit 2; neither → exit 2; one failed item → exit 4.
- [ ] **Step 2:** run `uv run pytest tests/unit/test_natsort.py tests/integration/test_courses.py tests/integration/test_cli_jobs.py -k "course or natural"` → FAIL.
- [ ] **Step 3: Implement** as in Interfaces. `--media` becomes optional (`None`); text output: one line per item `criado|existente|falhou: <job_id or -> <relative path> [<code>]`, then a total line.
- [ ] **Step 4:** rerun → PASS.
- [ ] **Step 5: Commit** `feat(courses): create jobs for a whole course in natural order`

### Task 3: Workspace quota

**Files:**
- Modify: `src/babelith/config/settings.py` (all six ADR 0008 settings land here), `src/babelith/infrastructure/workspace.py`, `src/babelith/application/worker.py`, `src/babelith/cli/worker_cmd.py`
- Test: `tests/unit/test_settings.py` (create if absent), `tests/integration/test_worker.py`

**Interfaces:**
- Produces:
  - `ExecutionSettings` fields: `workspace_quota_mb: int | None = Field(None, ge=1)`, `workspace_high_water: float = Field(0.9, gt=0, le=1)`, `recovery_verify_sample: float = Field(0.02, ge=0, le=1)`, `recovery_verify_max_mb: int = Field(2048, ge=0)`, `gc_safety_hours: float = Field(24, ge=0)`, `failed_tmp_retention_days: float = Field(7, ge=0)`.
  - `QUOTA_DIRS = ("artifacts", "cache", "tmp", "jobs")` and `workspace_usage_bytes(ws: Workspace) -> int` in `infrastructure/workspace.py` (walks with `os.scandir`, never follows links/reparse points, skips unreadable entries).
  - `WorkerSummary.suspended_reason: Literal["disk", "quota"] | None` (keep `suspended: bool`); `worker run --json` adds `"suspended_reason"`.
- Behavior (ADR 0008 §4): checked at the start of every `_run_engine_batch`. Usage ≥ quota → raise `_QuotaSuspended` before any `start_task`; handled like `_DiskSuspended` (log warning `fila suspensa: quota do workspace excedida; rode babelith gc`, exit loop with `--until-idle`, else sleep 30 s and re-check). No job or task changes state. Usage ≥ `high_water × quota` → `emit_event(job_of_first_ready_task, "quota_high", {"used_mb", "quota_mb"})` once per batch and a log warning; the batch runs.

- [ ] **Step 1: Failing tests**
  - `test_settings.py::test_m6_defaults_and_bounds`: defaults equal the Global Constraints values; `workspace_high_water=0` and `recovery_verify_sample=1.5` fail validation.
  - `test_worker.py::test_workspace_usage_counts_only_quota_dirs`: bytes written to `artifacts/`, `cache/`, `tmp/`, `jobs/` counted; `exports/` and `voices/` not.
  - `test_worker.py::test_quota_exceeded_suspends_without_failing_jobs`: quota 1 MB, 2 MB file in `cache/` before start → `run(until_idle=True)` returns `suspended_reason="quota"`, every job still `queued`, zero `TaskAttempt` rows.
  - `test_worker.py::test_quota_high_water_warns_and_runs`: usage between 90 % and 100 % → job completes, one `quota_high` event.
  - `test_worker.py::test_raising_the_quota_resumes`: after the suspended run, write `config.yaml` with a bigger quota → second run completes the job.
- [ ] **Step 2:** run `uv run pytest tests/unit/test_settings.py tests/integration/test_worker.py -k "quota or m6_defaults or usage"` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** rerun → PASS.
- [ ] **Step 5: Commit** `feat(worker): workspace quota with high-water warning and queue suspension`

### Task 4: Sampled integrity check of finished jobs at recovery

**Files:**
- Modify: `src/babelith/application/tasks.py` (`recover`, `RecoveryReport`), `src/babelith/application/worker.py` (`_recover` passes settings and `self.rng`)
- Test: `tests/integration/test_task_lifecycle.py`

**Interfaces:**
- Consumes: settings from Task 3.
- Produces: `recover(session, ws, worker_session_id, *, sample: float = 0.0, max_bytes: int = 0, rng: random.Random | None = None) -> RecoveryReport`; `RecoveryReport` gains `sampled_artifacts: int` and `corrupt_finished: int` (keep existing fields and order).
- Behavior (ADR 0008 §6): distinct artifacts referenced by `succeeded` tasks of jobs in terminal states; `rng.sample` of `ceil(sample × n)` (0 when `sample == 0`), hashed in that order until the cumulative `size` would exceed `max_bytes`. A corrupt/missing one: same invalidation as open jobs (`_invalidate` the task and descendants, task → `ready`), job → `state=queued`, `desired_state=active`, event `artifact_corrupt` with `{"stage", "outputs", "finished": true}`. Exports on disk are not touched.

- [ ] **Step 1: Failing tests**
  - `test_recovery_samples_finished_jobs_and_requeues_corrupt`: finished fake job, corrupt one artifact file, `sample=1.0`, big `max_bytes` → `corrupt_finished == 1`, job `queued`, the task `ready`, its descendants `pending`; running the worker completes the job again.
  - `test_recovery_sample_zero_hashes_nothing`: patch `babelith.application.tasks.verify` to count calls; finished job only → zero calls and `sampled_artifacts == 0`.
  - `test_recovery_respects_max_bytes`: three artifacts of 1 KB, `max_bytes=2048`, `sample=1.0` → `sampled_artifacts == 2`.
- [ ] **Step 2:** run `uv run pytest tests/integration/test_task_lifecycle.py -k recovery` → FAIL.
- [ ] **Step 3: Implement.** Worker passes `sample=settings.recovery_verify_sample`, `max_bytes=settings.recovery_verify_max_mb * 1024 * 1024`, `rng=self.rng`.
- [ ] **Step 4:** rerun → PASS.
- [ ] **Step 5: Commit** `feat(recovery): sampled hash verification of finished jobs`

### Task 5: Garbage collector and full verification (`babelith gc`)

**Files:**
- Create: `src/babelith/application/gc.py`, `src/babelith/cli/gc_cmd.py`
- Modify: `src/babelith/cli/__init__.py` (register `gc`)
- Test: `tests/integration/test_gc.py`, `tests/integration/test_cli_gc.py`

**Interfaces:**
- Consumes: `WorkerLock`, `WorkerAlreadyRunning`, `verify`, `artifact_path`, `TakesDoc` (`dub/takes.py`), `FitDoc` (`dub/fit_doc.py`), settings from Task 3, `_invalidate`/requeue logic from Task 4 (extract a shared `requeue_corrupt(session, task: Task, n_outputs: int, finished: bool) -> None` in `tasks.py`).
- Produces:
  - `GcCategory = Literal["orphan_artifact", "loose_file", "failed_tmp", "cache_entry", "staging"]`
  - `@dataclass(frozen=True) GcItem: category: GcCategory; path: Path; size: int; artifact_id: str | None = None`
  - `@dataclass GcPlan: items: list[GcItem]` with `bytes_by_category() -> dict[str, int]`
  - `@dataclass GcResult: removed: int; freed_bytes: int; errors: list[tuple[str, str]]` (path, error class name)
  - `plan_gc(session, ws, settings: ExecutionSettings, now: datetime) -> GcPlan`
  - `apply_gc(session, ws, plan: GcPlan, settings, now) -> GcResult`
  - `@dataclass VerifyReport: checked: int; bad: list[str]` (artifact ids) and `verify_all(session, ws, *, requeue: bool) -> VerifyReport`
- Rules (ADR 0008 §5), every category filtered by mtime older than `gc_safety_hours`:
  1. `orphan_artifact`: `artifact` row with no `task_output` → row and file.
  2. `loose_file`: file under `artifacts/sha256/` with no row whose `relative_path` matches.
  3. `failed_tmp`: `tmp/<job>/<task>/<attempt>` whose attempt row is `failed` (or has no row) and ended/mtime older than `failed_tmp_retention_days`; never an attempt that is `running`.
  4. `cache_entry`: `cache/tts/**/<key>.wav|.json` and `cache/fit/**` pairs whose `.wav` absolute path appears in no `wav_path` of any `TakesDoc`/`FitDoc` artifact referenced by a `task_output` (any job state). A doc that fails to parse → **abort the cache category** (no cache items in the plan) and log why. `cache/adapt` is never collected (its keys are not recorded in outputs).
  5. `staging`: files in `cache/tts/staging` and `cache/fit/staging`.
  `apply_gc` re-evaluates each item right before deleting (row still unreferenced, file still unreferenced/old); removes rows and files one by one in short transactions; an `OSError` goes to `errors` and the run continues. Empty parent dirs under `artifacts/`, `cache/`, `tmp/` are removed.
- CLI: `babelith gc [--apply] [--verify] [--json]`. Holds `WorkerLock(ws.lock_path, new_id("gcs"))` for the whole run; `WorkerAlreadyRunning` → stderr `erro: o worker está em execução; encerre-o antes do gc.` exit 5. Without `--apply`: prints the plan per category (`<categoria>: <n> itens, <MB> MB`) and `nada foi removido (use --apply)`. `--verify` runs `verify_all(requeue=apply)`; any bad → exit 4. JSON: `{"dry_run", "plan": {cat: {"items", "bytes"}}, "result": {...}|null, "verify": {...}|null}`.

- [ ] **Step 1: Failing tests** (`test_gc.py`, fake-completed job fixtures; set mtimes with `os.utime`)
  - `test_plan_lists_each_category`: one item per category built by hand → plan has exactly those five items; `exports/x.mkv`, `voices/v.wav`, `logs/a.log` never appear.
  - `test_referenced_artifacts_and_live_cache_are_kept`: completed dub job → plan empty.
  - `test_safety_window_keeps_recent_files`: orphan artifact with mtime now → not planned.
  - `test_running_attempt_tmp_is_kept`: `running` attempt dir older than retention → not planned.
  - `test_unparseable_doc_aborts_cache_category`: corrupt one referenced TakesDoc file → no `cache_entry` items, other categories still planned.
  - `test_apply_rechecks_before_delete`: plan, then link the orphan artifact to a task via `record_output`, then `apply_gc` → artifact row and file still present, `removed` excludes it.
  - `test_apply_removes_and_reports_errors`: make one planned file undeletable (open handle on Windows or monkeypatch `Path.unlink` to raise `PermissionError` for it) → others removed, `errors == [(path, "PermissionError")]`.
  - `test_verify_all_requeues_when_asked`: corrupt one artifact; `verify_all(requeue=False)` reports it and changes nothing; `requeue=True` requeues as in Task 4.
- [ ] **Step 2:** run `uv run pytest tests/integration/test_gc.py` → FAIL.
- [ ] **Step 3: Implement `gc.py`.**
- [ ] **Step 4:** rerun → PASS.
- [ ] **Step 5: CLI tests** (`test_cli_gc.py`): dry-run lists and removes nothing (files still exist), exit 0; `--apply` removes; holding a `WorkerLock` in the test process → exit 5; `--verify` with a corrupt artifact → exit 4.
- [ ] **Step 6:** implement `gc_cmd.py`, run `uv run pytest tests/integration/test_cli_gc.py tests/integration/test_gc.py` → PASS.
- [ ] **Step 7: Commit** `feat(gc): dry-run garbage collector and full artifact verification`

### Task 6: Course report and structural QA (`babelith courses`)

**Files:**
- Modify: `src/babelith/application/courses.py`, `src/babelith/application/exports.py` (extract the existing "export refused" rule into `export_blockers(session, job: Job) -> list[str]` if inline; `babelith export` must keep its behavior)
- Create: `src/babelith/cli/courses_cmd.py`
- Modify: `src/babelith/cli/__init__.py` (register `courses`)
- Test: `tests/integration/test_courses.py`, `tests/integration/test_cli_courses.py`

**Interfaces:**
- Consumes: `course_media` (Task 2), `list_issues`, `export_blockers`.
- Produces:
  - `ProblemCode = Literal["JOB_STUCK", "COMPLETED_WITH_UNFINISHED_TASK", "OUTPUT_MISSING", "DUB_INCOMPLETE"]`
  - `@dataclass CourseProblem: job_id: str; code: ProblemCode; detail: str` (ids/stage names only)
  - `@dataclass MediaRow: media_id: str; path: str (relative to source_root); duration_ms: int; job_id: str | None; state: str | None; priority: int | None; progress: tuple[int, int] | None; blockers_open: int; warnings_open: int; accepted: int; export_ready: bool; last_error_code: str | None`
  - `@dataclass CourseReport: course_id: str; title: str; total_duration_ms: int; rows: list[MediaRow]; counts: dict[str, int]` (keys `ready`, `review`, `failed`, `active`, `no_job`) `; problems: list[CourseProblem]`
  - `list_courses(session) -> list[dict[str, Any]]` (`id`, `title`, `media`, `jobs`)
  - `course_status(session, ws, course_id: str) -> CourseReport` — per media, the newest job (highest `seq`) is the row's job.
- Invariants (ADR 0008 §7): `JOB_STUCK` = non-terminal job with no task in `pending|ready|running|retry_wait`; `COMPLETED_WITH_UNFINISHED_TASK` = `completed*` job with a task not `succeeded`; `OUTPUT_MISSING` = `succeeded` task with no `task_output` row, or whose artifact file does not exist (`is_file`, no hashing); `DUB_INCOMPLETE` = dub-mode `completed*` job without a `mix` output, or whose `FitDoc` lacks an item for an utterance of `plan_utterances`.
- CLI: `courses list [--json]`; `courses status <course_id> [--json]` → exit 0 without problems, 4 with problems, 2 unknown course. Text: one line per media `<estado> <progresso> <bloqueios> <pronto?> <caminho relativo>`, then totals, then `problemas:` lines.

- [ ] **Step 1: Failing tests**
  - `test_course_status_counts_and_rows`: course of 3 media: one completed full job, one `needs_review` with an open blocker, one without job → counts `{"ready":1,"review":1,"failed":0,"active":0,"no_job":1}`, rows in natural order, `export_ready` true only for the first.
  - `test_detects_each_problem`: build each invariant violation by direct DB edits → exactly one problem of each code.
  - `test_report_never_contains_lesson_text`: issue excerpts set to a sentinel string → sentinel absent from `json.dumps(asdict(report))`.
  - `test_cli_courses.py`: `courses list --json` lists the course; `courses status` exit 0 clean, exit 4 with a stuck job, exit 2 unknown id; `babelith export` of a job with an open blocker still exits 4 (regression for the extraction).
- [ ] **Step 2:** run `uv run pytest tests/integration/test_courses.py tests/integration/test_cli_courses.py` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** rerun, plus `tests/integration/test_export_m5.py` → PASS.
- [ ] **Step 5: Commit** `feat(courses): per-course status and structural QA invariants`

### Task 7: Crash points and the course-level fault-injection suite

**Files:**
- Create: `src/babelith/util/faults.py`, `tests/e2e/test_m6_course_faults.py`
- Modify: `src/babelith/application/tasks.py` (`commit_task`: two crash points)
- Test: `tests/unit/test_faults.py`, `tests/e2e/test_m6_course_faults.py`

**Interfaces:**
- Produces: `FAULT_ENV = "BABELITH_FAULT_CRASH_AT"`; `crash_point(name: str, stage: str | None = None) -> None` — the env value is a comma list of `name` or `name@stage`; on a match it writes one line `fault <name>` to stderr and calls `os._exit(86)`; unset/empty → returns immediately. Points in `commit_task`: `commit.after_promote` (after the promote loop, before `_still_owned`) and `commit.before_db_commit` (just before the final `session.flush()`), both with `stage=claim`'s task stage.
- Test harness (in the e2e module): course dir with copies of `video_lesson_1min` named `01 intro.mp4`, `02 cores.mp4`, `10 luz.mp4` (copies in `tmp_path`, never the fixture); helpers from `test_m4_cli_e2e` (`cli`, `_env`, `_profiles`, `_kill_tree`); worker started with `subprocess.Popen`; waits by polling `TaskAttempt`/`Task` states with a 180 s deadline.
- Shared end assertions `assert_course_healthy(ws, course_id)`: every job terminal; `courses status` exit 0; no task has more than one `succeeded` attempt (proof that finished work was not redone); every referenced artifact passes `verify`.

- [ ] **Step 1: Failing unit tests** (`test_faults.py`): unset env → returns; `name@asr` matches only that stage; a subprocess running `crash_point("x")` with the env set exits 86 and prints `fault x`.
- [ ] **Step 2:** implement `faults.py` and the two calls; `uv run pytest tests/unit/test_faults.py` → PASS.
- [ ] **Step 3: E2E tests** (`pytest.mark.ffmpeg, pytest.mark.slow`), mode `full`, profile `fake`, each ending with `assert_course_healthy` unless stated:
  - `test_kills_in_asr_tts_and_commit`: worker with `delay_ms` → kill while an `asr` attempt is running; restart → kill after ≥1 `tts` succeeded and while another runs; restart with `BABELITH_FAULT_CRASH_AT=commit.after_promote@fit` → exit 86; restart with `commit.before_db_commit@mix` → exit 86; final restart without the env `--until-idle`. Also assert ≥4 attempts with status `interrupted` and that a `gc` dry-run plans the loose file from the after-promote crash only once it is older than the window (set `gc_safety_hours: 0` in `config.yaml`).
  - `test_disk_low_mid_course_then_resume`: after the first job completes, set `min_free_disk_mb` above free space via `config.yaml` → run exits with `suspended_reason="disk"`, exactly one job `failed` with `DISK_FULL` (ADR 0003 §5); restore setting, `jobs retry` it, run → healthy.
  - `test_quota_mid_course_then_gc`: quota below usage after job 1 → `suspended_reason="quota"`, no job failed; `gc --apply` + bigger quota → healthy.
  - `test_oom_in_one_job_others_finish`: in the same profiles dir add `fake_oom.yaml` (= `fake` with ASR `behavior.fail_code_on: {"OOM": 99}`); create the three jobs one by one with `--media` (`02` with `--profile fake_oom`, the others with `--profile fake`) → the `fake_oom` job `failed` with `last_error_code == "OOM"` after `max_attempts`, the other jobs completed, the worker never crashed (one run, exit 0), `courses status` exit 0.
  - `test_changed_source_fails_only_that_job`: after import, append a byte to `10 luz.mp4` → that job fails with the changed-source code used by M5 (`test_changed_source_refused`), the others complete.
  - `test_cancel_one_job_others_finish`: cancel `02` while running → `02` `cancelled`, others completed, healthy otherwise.
- [ ] **Step 4:** run `uv run pytest tests/e2e/test_m6_course_faults.py -m "ffmpeg or not ffmpeg"` → each test either PASSES or exposes a bug. For each bug: write the smallest unit/integration test that reproduces it in the module that owns the code, fix it there, rerun. Record every bug found in the commit message body.
- [ ] **Step 5:** full suite → PASS.
- [ ] **Step 6: Commit** `test(m6): course-level fault injection (kills, disk, quota, OOM, source change, cancel)` (and separate `fix(...)` commits per bug found).

### Task 8: Offline guard

**Files:**
- Create: `tests/offline/sitecustomize.py`, `tests/e2e/test_m6_offline.py`
- Test: `tests/e2e/test_m6_offline.py`

**Interfaces:**
- `tests/offline/sitecustomize.py`: when `BABELITH_TEST_NO_NETWORK=1`, wraps `socket.socket.connect` and `connect_ex` to raise `OSError("network blocked by test")` for any address that is not loopback (`127.0.0.0/8`, `::1`, `localhost`) or an `AF_UNIX` path. Loaded by prepending `tests/offline` to `PYTHONPATH` in the env of the CLI and the worker; if `build_runtime_env` drops `PYTHONPATH`, add an explicit allow-list entry for `PYTHONPATH` **only when** `BABELITH_TEST_NO_NETWORK` is set (comment it as test-only).

- [ ] **Step 1: Failing test** `test_full_course_runs_with_network_blocked`: sanity first — `uv run python -c "import socket; socket.create_connection(('1.1.1.1', 53), 2)"` under the guarded env exits non-zero with `network blocked by test`, and the same probe from inside a fake runtime process fails too (a fake engine behavior `probe_network: true` that reports the error in its `ready` payload, recorded in the `engine_loaded` event); then import a 2-media course, `jobs create --course … --mode full --profile fake`, `worker run --until-idle` → exit 0, `courses status` exit 0, `export` of both jobs exit 0.
- [ ] **Step 2:** run → FAIL; implement the guard and the `probe_network` behavior in `runtimes/fake/fake_engine.py`.
- [ ] **Step 3:** rerun → PASS.
- [ ] **Step 4: Commit** `test(m6): full course with the network blocked in core and runtimes`

### Task 9: Gate runner, runbook, status

**Files:**
- Create: `src/babelith/bench/m6_gate.py`, `scripts/m6/gate_run.ps1`, `tests/e2e/test_m6_gate_rehearsal.py`, `docs/runbooks/m6-lote.md`, `docs/benchmarks/M6.md`
- Modify: `docs/STATUS.md`, `docs/adr/0008-m6-batch-resilience.md` (amendments for anything decided during Tasks 1–8, e.g. `job.seq`, `quota_high` event target)
- Test: `tests/unit/test_m6_gate.py`, `tests/e2e/test_m6_gate_rehearsal.py`

**Interfaces:**
- Consumes: `course_status` (Task 6), `TaskAttempt`, `JobEvent`.
- Produces:
  - `@dataclass M6Snapshot: course_id: str; total_duration_ms: int; jobs: int; terminal: int; completed: int; problems: int; redone_tasks: int; interrupted_by_stage: dict[str, int]; crash_exits: int; offline_confirmed: bool | None; stage_wall_s: dict[str, float]; peak_vram_mb: float | None; peak_ram_mb: float | None`
  - `collect_m6(session, ws, course_id: str, *, offline_confirmed: bool | None, crash_exits: int, peaks: dict[str, float | None]) -> M6Snapshot`
  - `evaluate_m6_gate(snap: M6Snapshot, *, min_duration_ms: int = 3 * 3600 * 1000) -> dict[str, bool]` with keys `several_videos` (jobs ≥ 2), `duration_3h`, `all_terminal`, `no_problems`, `no_redone_tasks`, `killed_in_asr`, `killed_in_tts`, `crashed_in_commit` (crash_exits ≥ 1), `offline` (`offline_confirmed is True`).
  - `python -m babelith.bench.m6_gate --workspace <ws> --course <id> --offline yes|no|unknown --crash-exits N --out <json>` writes the snapshot and checks and prints a Markdown table.
- `gate_run.ps1` params `-CourseDir`, `-Profile`, `-Target`, `-Mode full`, `-Workspace`: (1) tests `Test-NetConnection 1.1.1.1 -Port 443` and asks the user to disconnect if it succeeds; (2) `import`, `jobs create --course`; (3) starts `worker run` and kills it (`taskkill /T /F`) once on the first `asr` attempt running, once on the second `tts` succeeded; (4) one run with `BABELITH_FAULT_CRASH_AT=commit.after_promote@translate`; (5) final `worker run --until-idle`; (6) samples `nvidia-smi` and process RSS every 5 s to a CSV; (7) calls the gate module. Logs to `<ws>\logs\m6-gate-<timestamp>.log`.

- [ ] **Step 1: Failing tests** `test_m6_gate.py`: snapshot with every condition met → all checks true; `duration_3h` false at 3 h − 1 ms; `offline` false when `None`; `no_redone_tasks` false when `redone_tasks == 1`.
- [ ] **Step 2:** implement `m6_gate.py` → PASS.
- [ ] **Step 3: Rehearsal** `test_m6_gate_rehearsal.py` (slow, ffmpeg): the Task 7 kill flow on a 3-media fake course, then `evaluate_m6_gate(..., min_duration_ms=0)` with `offline_confirmed=True` → all checks true. Record its output in `docs/benchmarks/M6.md` as the fake rehearsal (real gate `NOT_RUN`).
- [ ] **Step 4: Docs.** Runbook (create course jobs, priority, quota, gc dry-run/apply/verify, courses status, recovery, what to do on each suspended reason, `cpu_task_concurrency` reserved, how to run the gate). STATUS: milestone M6, gate table (each ADR 0008 decision → PASS (fake)/PASS/NOT_RUN with test names), verification table with real counts, next tasks.
- [ ] **Step 5: Verification** (each without `rtk`, report exit codes and skip counts in STATUS):
  `uv run pytest -m "ffmpeg or not ffmpeg"; echo "exit=$?"`, `uv run ruff check; echo "exit=$?"`, `uv run ruff format --check; echo "exit=$?"`, `uv run pyright; echo "exit=$?"`.
- [ ] **Step 6: Commit** `docs(m6): gate runner, runbook, benchmarks and status`
