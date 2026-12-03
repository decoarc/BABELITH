# M5 — Sincronização e export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** turn the M4 takes into the final dubbed lesson:
- every take fitted into its window (lead, then atempo ≤ 1.15, then automatic re-adaptation, then a blocker);
- one continuous loudness-normalized dub track;
- an MKV with the original video (stream copy), the original audio, the dub and both subtitle tracks, plus sidecars and a SHA-256 manifest.

**Architecture:** modes `audio` and `full` replace `build_dub_preview` with two CPU stages:

```
… plan_utterances → adapt × N → tts × N → fit → mix
```

- **`fit`** is one task per job.
  - It walks the utterances in time order, places each `ok` take (lead, atempo), normalizes its level and writes a `FitDoc`.
  - Its success hook opens fit issues and, for over-window items, writes reduced budgets (`fit_budget`). It then resets the affected `adapt`/`tts` batches plus `fit`/`mix`, which is one LLM load and one TTS load per round.
- **`mix`** renders the 48 kHz timeline in blocks, runs a two-pass `loudnorm` (−16 LUFS, ≤ −1 dBTP) to a stereo FLAC, and writes `dub_report.json`.
- **`babelith export`** muxes the MKV (mode `full`) or writes the FLAC sidecar (mode `audio`) straight into `exports/…/r<rev>/`. It writes a temp file, verifies it with ffprobe, video packet hash and duration, and then renames it.

The jobs already created by M4 keep `build_dub_preview` (its executor stays registered).

**Tech Stack:** core only. FFmpeg (`atempo`, `loudnorm`, `ebur128`, mux), `numpy` and `soundfile`. No new dependency, no runtime, no model.

**Spec:** `docs/SPEC.md` §5.5 (fit policy, per-utterance loudness), §5.6, §5.7, §13 (M5, AC-02, AC-05, AC-07), §14. Decisions: `docs/adr/0007-m5-fit-mix-export.md` (approved design, automatic re-fit option A). Prior: `docs/adr/0006-m4-dubbing.md`.

## Global Constraints

- **FFmpeg:** always an argument list with `-nostdin` and `-n`, never `-y`, never a shell. Originals are never written. Every output goes to a temp name in the same directory, then `os.replace` after verification.
- **Fit policy (spec §5.5, ADR 0007 §2–3):**
  1. lead;
  2. `atempo` with the smallest ratio that fits, within `[1.0, max_tempo]` (default 1.15);
  3. re-adaptation with a reduced budget, at most `max_fit_regenerations` rounds (default 2), never for `manual` utterances;
  4. then `DUB_OVER_WINDOW` as a **blocker**.

  Never speed up beyond `max_tempo`. Never delete or cut speech. Never delay a start.
  - `min_tempo` (default 0.90) is validated (0.5 ≤ min_tempo ≤ 1.0 ≤ max_tempo ≤ 2.0) but never applied.
  - Reduced budget: `floor(budget × (window_end_ms − window_start_ms) / natural_duration_ms)`, never above the current budget, never below 0.
- **Per-take level:** gain toward RMS `rms_target_dbfs` (default −20.0), capped so the sample peak stays ≤ −1.0 dBFS. Computed with numpy in the core.
- **Mix:**
  - 48 000 Hz;
  - two-pass `loudnorm` with `I=-16`, `TP=-1`, `LRA=11`, `linear=true`;
  - output stereo FLAC;
  - track length = source audio duration in samples (`ms_to_sample`);
  - a track with no audible take (measured input `-inf`) is written as silence, without loudnorm.
- **Profiles:**
  - `params.fit`: `{max_tempo: 1.15, min_tempo: 0.90, max_fit_regenerations: 2, rms_target_dbfs: -20.0}`;
  - `params.mix`: `{loudness_lufs: -16, true_peak_dbtp: -1, lra: 11, sample_rate: 48000, channels: 2}`;
  - `params.export`: `{audio_codec: flac}` (`flac | aac`; AAC at 192 kb/s).

  The same values go in `balanced`, `fast` and `fake`. Invalid ranges make `jobs create` exit 2.
- **MKV (ADR 0007 §6):**
  - Mapped streams, in this order:
    1. `0:v:0` copy;
    2. the original audio (`media.audio_stream_index`) copy, `title=Original`, `language=<ISO 639-2 of the source>`;
    3. the dub, `title=Dublado PT-BR`, `language=por`, disposition `default`;
    4. the subtitles SRT source then target, `title=Original` / `PT-BR`, no `default`.
  - `-map_chapters 0`.
  - The dub input gets `-itsoffset <timeline_offset_ms/1000>`.
  - Every other source stream is dropped and listed (manifest + CLI warning).
  - A source with no video gives an MKV with audio and subtitles and a warning.
  - Never `-c:v` other than `copy`.
- **ISO 639-2 map:** `en→eng`, `zh→chi`, `pt→por`, otherwise `und`, from the BCP-47 primary subtag.
- **Export verification:**
  - stream kinds and languages as planned;
  - `video_packet_hash(mkv) == video_packet_hash(source)`;
  - dub stream duration within 100 ms of the original audio stream duration (ffprobe);
  - `sha256(source) == media.sha256`, checked before the mux (exit 2 "a mídia de origem mudou desde a importação") and after it.

  Any failure removes the temp file and gives exit 4.
- **Blockers:** `export` of a dub job with any open blocker → exit 4 ("o job tem bloqueios abertos: …"). `jobs accept` sets an issue's status to `accepted` with `resolution = reason`.
- **Lesson text and reasons never in logs/events/error messages.** Counts, ids and codes only. Acceptance reasons live in the DB and the manifest only.
- **Long/GPU jobs** run in the user's terminal. Verification without `rtk`, checking the exit code. The CLI talks PT-BR. Code and commits are in English.

## Review Focus

1. **A dub track with no audible take.** Every take failed and was accepted, or the lesson has no translated speech. `mix` writes a silent track of the exact source length: no loudnorm on `-inf`, no NaN, no crash. The export still verifies duration. *Test:* `test_mix.py::test_silent_track_skips_loudnorm`.
2. **A source whose audio starts at a non-zero PTS** (`video_delayed_audio`, audio at 1.0 s). In the MKV, the dub stream's start time equals the original audio's within 20 ms. *Test:* `test_mux.py::test_dub_aligned_with_delayed_audio`.
3. **An over-window take followed by a led utterance.** The next utterance is never delayed. Its earliest start counts the previous take as ending at most at that take's `window_end_ms`. The overlap shows as the previous item's `over_window`, never as a silent shift. *Test:* `test_fit_plan.py::test_overflow_never_pushes_next_start`.
4. **Re-fit that cannot converge.** The fake LLM cannot shorten enough, or the item is `manual`. Re-fit stops after `max_fit_regenerations` rounds with a `DUB_OVER_WINDOW` blocker, the job ends `needs_review`, and no task loops. *Test:* `test_worker_fit.py::test_refit_stops_after_max_rounds`.
5. **Exporting twice, or an export that fails mid-way.** The second export goes to a `-2` name and the first stays byte-identical. A failed mux leaves no `.partial` file and no half-written group. *Test:* `test_export_m5.py::test_second_export_never_overwrites_and_failure_leaves_nothing`.

---

### Task 1: ADR, profiles, `fit_budget`, pipeline M5

**Files:**
- Commit `docs/adr/0007-m5-fit-mix-export.md`, already written.
- Create:
  - `src/babelith/infrastructure/db/migrations/versions/0004_fit_budget.py`;
  - `src/babelith/config/dub_params.py`.
- Modify:
  - `config/profiles/{balanced,fast,fake}.yaml`: `params.fit`, `params.mix`, `params.export`;
  - `infrastructure/db/models.py`: `FitBudget`;
  - `application/planning.py`: `PIPELINE_M5`, `pipeline_for`;
  - `application/expansion.py`: `expand_dub_batches` wires `fit`/`mix`;
  - `application/jobs.py`: validate params at create.
- Test:
  - `tests/integration/test_jobs.py`;
  - `tests/integration/test_db.py`;
  - `tests/integration/test_expansion.py`;
  - `tests/unit/test_dub_params.py`.

**Interfaces:**
- Produces:
  - `FitBudget` (table `fit_budget`):
    - `id`, `job_id` (FK job, `ondelete=CASCADE`), `unit_id`, `round: int`, `budget_ms: int`, `created_at`;
    - `UniqueConstraint(job_id, unit_id)`.
  - `PIPELINE_M5 = (*PIPELINE_M3, plan_utterances, adapt, tts, StageSpec("fit", ("plan_utterances",), CPU_ENGINE, "fit"), StageSpec("mix", ("plan_utterances",), CPU_ENGINE, "mix"))`.
    - `PIPELINE` (lookups) = M5 plus `build_dub_preview` (legacy).
    - `pipeline_for(dub mode)` → `PIPELINE_M5`.
  - `expand_dub_batches` adds edits:
    - `fit` depends on every `adapt` and `tts`;
    - `mix` depends on `fit`;
    - a legacy `build_dub_preview` keeps its M4 wiring.
  - `config/dub_params.py`:
    - `FitParams`, `MixParams`, `ExportParams` (pydantic, `extra="forbid"`, the ranges of Global Constraints);
    - `validate_dub_params(params: Mapping[str, Mapping[str, Any]]) -> None` raises `INVALID_INPUT`.

- [ ] **Step 1: Write failing tests.**
  - `test_jobs.py::test_dub_job_plans_fit_and_mix`: a `full` job has `plan_utterances`, `fit`, `mix` and no `build_dub_preview`. A `subtitles` job is unchanged.
  - `test_expansion.py::test_fit_and_mix_wiring`: after `plan_utterances` expands 2 batches:
    - the deps of `fit` are {plan_utterances, adapt×2, tts×2};
    - the deps of `mix` ⊇ {plan_utterances, fit}.
  - `test_expansion.py::test_legacy_preview_job_still_expands`: a job whose tasks were planned with `build_dub_preview` (insert it by hand) keeps the M4 edges and gets no `fit`.
  - `test_db.py::test_migration_0004_fit_budget`: upgrade from 0003 creates `fit_budget`. The unique `(job_id, unit_id)` is enforced.
  - `test_dub_params.py`:
    - `max_tempo: 2.5` → `INVALID_INPUT`;
    - `audio_codec: mp3` → `INVALID_INPUT`;
    - an unknown key → `INVALID_INPUT`;
    - the three shipped profiles validate.
- [ ] **Step 2: Run, watch them fail.** `uv run pytest tests/integration/test_jobs.py tests/integration/test_expansion.py tests/integration/test_db.py tests/unit/test_dub_params.py -q -p no:cacheprovider`. Expected: FAIL (no `fit` stage, no table, no module).
- [ ] **Step 3: Implement.** Add `"fit"` and `"mix"` to `algo_version` with version 1 (constants in Task 4 / Task 5; use placeholders `FIT_ALGO_VERSION = 1`, `MIX_ALGO_VERSION = 1` in `dub_stages.py` now). Executors for `fit`/`mix` are not registered yet. Adjust M4 expectations that assert `build_dub_preview` for new jobs only where the stage list changed.
- [ ] **Step 4: Full suite.** `uv run pytest -m "ffmpeg or not ffmpeg" -q -p no:cacheprovider`. Expected: exit 0. Any M4 worker test that ran a job to completion now stops at `fit`, because it is not executable yet. Mark those tests `xfail(strict=True, reason="fit/mix: Task 4–5")` and record a ledger ruling; Task 5 removes every such marker.
- [ ] **Step 5: Commit.** `feat(m5): ADR 0007, fit/mix stages, fit_budget table and dub params`

### Task 2: Pure fit placement

**Files:**
- Create:
  - `src/babelith/dub/fit.py`;
  - `tests/unit/test_fit_plan.py`.

**Interfaces:**
- Produces:
  - `FitInput` (frozen dataclass): `id`, `start_ms`, `window_start_ms`, `window_end_ms`, `duration_ms` (natural take; 0 when not ok), `ok: bool`, `estimated_ms`, `target_ms: int | None`.
  - `FitPlacement` (frozen dataclass): `id`, `status: Literal["ok", "over_window", "failed"]`, `placed_start_ms`, `tempo: float` (1.0 = untouched, 3 decimals, rounded **up**), `shift_ms` (≥ 0, how much earlier than `start_ms`), `final_ms` (expected duration after tempo), `overflow_ms` (≥ 0), `squeeze: float | None` (`estimated_ms / target_ms` when `target_ms`).
  - `plan_fit(items: Sequence[FitInput], max_tempo: float) -> list[FitPlacement]`: input in any order, output in time order.
  - `reduced_budget(budget_ms: int, window_ms: int, natural_ms: int) -> int`.

Algorithm (sequential over items sorted by `start_ms, id`; `prev_end` starts at 0):

```
earliest = max(window_start, min(prev_end, start))   # never later than start
if not ok: status failed; prev_end unchanged
elif start + d <= window_end: place at start, tempo 1
elif earliest + d <= window_end: place at window_end - d (shift = start - placed)
else:
    avail = window_end - earliest
    r = ceil3(d / avail) if avail > 0 else inf
    if r <= max_tempo: place at earliest, tempo r, final = ceil(d / r)
    else: place at earliest, tempo max_tempo, final = ceil(d / max_tempo),
          overflow = earliest + final - window_end, status over_window
prev_end = min(placed + final, window_end)
```

- [ ] **Step 1: Write failing tests.**
  - `test_fits_untouched`: d = 800 in window [1000, 2000], start 1000 → placed 1000, tempo 1.0, shift 0.
  - `test_leads_before_speeding`: start 1200, window [900, 2000], d = 1000 → placed 1000, shift 200, tempo 1.0.
  - `test_tempo_smallest_ratio`: start 1000, window [1000, 2000], d = 1100 → tempo 1.1, final 1000, status ok.
  - `test_over_max_tempo_is_overflow`: d = 1300, window 1000 → tempo 1.15, final 1131, overflow 131, `over_window`.
  - `test_overflow_never_pushes_next_start` (Review Focus 3):
    - A: start 0, window [0, 1000], d = 1500 → over_window.
    - B: start 1000, window [900, 3000], d = 500 → placed 1000, not later.
  - `test_lead_stops_at_previous_take_end`:
    - A ends at 950;
    - B: start 1100, window [900, 1600], d = 650 → placed 950, shift 150.
  - `test_failed_take_keeps_slot`: `ok=False` → failed; the next item may lead into its window.
  - `test_zero_window`: window_start == window_end == start, d = 400 → over_window, overflow 348 (= ceil(400/1.15)), never dropped.
  - `test_squeeze_reported`: estimated 3000, target 2000 → squeeze 1.5.
  - `test_reduced_budget`:
    - `reduced_budget(950, 1000, 1500) == 633`;
    - never above the current budget: `reduced_budget(950, 1000, 900) == 950`;
    - `reduced_budget(950, 0, 1500) == 0`.
- [ ] **Step 2: Run, watch them fail.** `uv run pytest tests/unit/test_fit_plan.py -q -p no:cacheprovider`. Expected: FAIL (no module).
- [ ] **Step 3: Implement** `dub/fit.py`, pure: no I/O, no numpy.
- [ ] **Step 4: Run.** Same command. Expected: all pass.
- [ ] **Step 5: Commit.** `feat(fit): pure take placement with lead, bounded atempo and overflow`

### Task 3: Audio operations — atempo, level, loudness

**Files:**
- Create:
  - `src/babelith/audio/fitops.py`;
  - `src/babelith/audio/loudness.py`;
  - `tests/integration/test_audio_ops.py` (marked `ffmpeg`).
- Modify: `src/babelith/dub/tts_cache.py`: `TTSCache(cache_root, name: str = "tts")`, so the fit cache is `TTSCache(root, "fit")` and the staging dir stays per cache.

**Interfaces:**
- Produces:
  - `build_atempo_args(src: Path, dst: Path, tempo: float, sample_rate: int = 48000) -> list[str]`:
    - `ffmpeg -nostdin -hide_banner -loglevel error -n -i src -af atempo=<tempo>,aresample=<sr> -ac 1 -ar <sr> -c:a pcm_s16le dst`;
    - with `tempo == 1.0` there is no `atempo` (resample only).
  - `render_take(src: Path, dst: Path, tempo: float, sample_rate: int = 48000) -> int`: runs it and returns the measured duration in ms. `FFmpegError` on failure. A partial `dst` is removed.
  - `level_gain_db(wav: Path, rms_target_dbfs: float, peak_cap_dbfs: float = -1.0) -> float`:
    - gain = target − rms, reduced so peak + gain ≤ cap;
    - 0.0 for digital silence.
  - `apply_gain(src: Path, dst: Path, gain_db: float) -> None`: PCM16 mono, clipped to int16, written block by block.
  - `LoudnessStats` (frozen): `input_i`, `input_tp`, `input_lra`, `input_thresh`, `target_offset` (floats; `input_i` may be `-inf`).
  - `measure_loudness(src: Path, i: float, tp: float, lra: float) -> LoudnessStats`: first pass, `loudnorm=...:print_format=json -f null -`, parses the JSON block from stderr.
  - `build_loudnorm_args(src, dst, stats, *, i, tp, lra, sample_rate, channels, codec: Literal["flac","pcm_s16le"]) -> list[str]`: second pass with `measured_*` and `linear=true`, then `aresample=<sr>`, `-ac <channels>`.
  - `integrated_loudness(src: Path) -> float`: via `ebur128` (for verification and tests).

- [ ] **Step 1: Write failing tests** (all `@pytest.mark.ffmpeg`).
  - `test_atempo_shortens`: 1000 ms sine 24 kHz, tempo 1.10 → measured 909 ± 15 ms, 48 kHz mono.
  - `test_tempo_one_only_resamples`: 24 kHz → 48 kHz, duration ± 2 ms.
  - `test_never_overwrites`: an existing `dst` → `FFmpegError`, `dst` unchanged.
  - `test_level_gain_hits_rms_target`: −30 dBFS RMS sine, target −20 → after `apply_gain`, RMS −20 ± 0.5 dB.
  - `test_level_gain_caps_peak`: a −3 dBFS-peak square wave, target −10 → peak ≤ −1.0 dBFS.
  - `test_level_gain_silence_is_zero`.
  - `test_loudnorm_two_pass_hits_target`: a 20 s mix of sine bursts and silence → output `integrated_loudness` −16 ± 1.0 LU, `input_tp`-checked peak ≤ −1.0 + 0.3, stereo 48 kHz FLAC, same sample count.
  - `test_measure_silence_is_minus_inf`: `measure_loudness` on silence → `input_i == -inf` (FFmpeg prints `-inf`).
- [ ] **Step 2: Run, watch them fail.** `uv run pytest tests/integration/test_audio_ops.py -q -p no:cacheprovider -m ffmpeg`. Expected: FAIL (no modules).
- [ ] **Step 3: Implement.** Stream with `soundfile` blocks (≤ 10 s). Parse the loudnorm JSON from the last `{…}` block of stderr.
- [ ] **Step 4: Run** the same command plus `tests/unit/test_tts_cache.py`. Expected: all pass.
- [ ] **Step 5: Commit.** `feat(audio): atempo render, per-take level and two-pass loudnorm helpers`

### Task 4: `fit` executor, issues and automatic re-fit

**Files:**
- Create:
  - `src/babelith/dub/fit_doc.py`;
  - `tests/integration/test_worker_fit.py`.
- Modify:
  - `application/dub_stages.py`: `run_fit`; `run_adapt` applies budget overrides;
  - `application/worker.py` `_prepare`: inject `params["_fit"]` for `adapt` and `fit`;
  - `application/expansion.py`: `sync_fit_issues`, `apply_refit`, `after_success` for `fit`;
  - `application/edits.py`: `job_fit_budgets`, `batch_fit_budgets`; `apply_dub_edit` deletes the unit's `fit_budget` and resets `fit`/`mix`;
  - `dub/takes.py` `issues_from_takes`: drop `DUB_OVER_WINDOW`.
- Test: `tests/integration/test_worker_fit.py`; adjust `tests/integration/test_worker_dub.py`, where over-window is now a fit issue.

**Interfaces:**
- Consumes: `plan_fit`, `reduced_budget` (Task 2); `render_take`, `level_gain_db`, `apply_gain`, `TTSCache(root, "fit")` (Task 3); `FitBudget` (Task 1).
- Produces:
  - `FitItem` (pydantic): `id`, `status: Literal["ok","over_window","failed","missing"]`, `start_ms`, `placed_start_ms`, `window_start_ms`, `window_end_ms`, `natural_ms`, `final_ms`, `tempo`, `shift_ms`, `overflow_ms`, `gain_db`, `squeeze: float | None`, `wav_path: str` ("" unless ok/over_window), `budget_ms`, `adaptation_status`, `round: int`.
  - `FitDoc`: `schema_version: Literal[1]`, `max_tempo`, `items: list[FitItem]` in time order, `missing_translation: list[str]`.
  - Stage `fit`: role `fit` (json). `FIT_ALGO_VERSION = 1`. `FIT_PARAM = "_fit"` (dict `unit_id → {"budget_ms", "round"}`, part of the fingerprint, stripped from runtime requests like `_edits`).
  - Fit cache key: sha256 of canonical JSON `{take_wav_sha (sidecar key of the TTS take), tempo, gain_db, sr: 48000, algo}`.
  - `sync_fit_issues(session, ws, fit_task) -> int`, on unit `fit:<utterance id>`:
    - `over_window` → `DUB_OVER_WINDOW` blocker (message with ids/ms only);
    - `squeeze > max_tempo` → `DUB_FAST_SPEECH` warning.
  - `apply_refit(session, ws, fit_task) -> int`: the number of utterances sent to a new round.
    - Picks `over_window` items with `adaptation_status != "manual"` and `round < max_fit_regenerations`.
    - Upserts `fit_budget(round + 1, reduced_budget(...))`.
    - Clears those items' `fit:` issues.
    - Resets the affected batches' `adapt` and `tts`, plus `fit` and `mix`, with `reset_tasks`.
    - Emits event `refit` `{round, items}`.
  - `after_success` for `fit`: `sync_fit_issues`, then `apply_refit`.
  - `run_adapt`: a unit with an entry in `params["_fit"]` uses `budget_ms = min(utterance budget, entry budget)`. The `DubUnit.budget_ms` written is that value, so `tts` targets it.

- [ ] **Step 1: Write failing tests** (`test_worker_fit.py`, fake profile, `audio_1min`).
  - `test_fit_places_every_ok_take`:
    - the job completes;
    - the `FitDoc` has one item per utterance;
    - all `ok` items have `wav_path` files at 48 kHz mono;
    - `placed_start_ms ≤ start_ms`.
  - `test_slow_voice_refits_then_fits`:
    - the fake TTS has `rate_sps: 4.0` against the planner's 5.5, so takes overflow;
    - after the run, at least 1 `fit_budget` row with round 1;
    - an adapt cache miss only for those units: the fake adapt call count equals the over-window count of round 0;
    - the final `FitDoc` has no `over_window` that is still below `max_fit_regenerations`.
  - `test_refit_stops_after_max_rounds` (Review Focus 4):
    - fake TTS `rate_sps: 1.0` (nothing can fit);
    - rounds stop at 2 (`fit_budget.round == 2`);
    - `fit` ran exactly 3 times (events `refit` = 2);
    - `DUB_OVER_WINDOW` blockers are open;
    - the job ends `needs_review`.
  - `test_manual_unit_never_refits`: a manual edit on an overflowing unit → no `fit_budget` row, a blocker after the first fit.
  - `test_refit_resets_batches_together`: right after the first `fit` commit, every affected `adapt` task is `pending`/`ready` at the same time and no `tts` is ready before all of them succeed.
  - `test_edit_clears_fit_budget`: `apply_dub_edit` on a refit unit deletes its row and resets `fit` and `mix`.
  - `test_fit_cache_reused`: a second job with the same inputs → `fit` does 0 renders (metric `rendered == 0`).
  - `test_fast_speech_warning`: a take with `target_ms` and `estimated/target > 1.15` → `DUB_FAST_SPEECH` warning, no refit.
- [ ] **Step 2: Run, watch them fail.** `uv run pytest tests/integration/test_worker_fit.py -q -p no:cacheprovider`. Expected: FAIL (`fit` has no executor).
- [ ] **Step 3: Implement.**
  - `run_fit` reads `utterances`, every `dub@batch` and `takes@batch` input.
    - It builds `FitInput`s (natural duration = take `duration_ms`).
    - It renders each `ok` take through `render_take` → level → the fit cache. On a cache hit it skips the render.
    - It writes `fit.json`. Metrics: `rendered`, `cached`, `over_window`, `fast_speech`.
    - A missing TTS take WAV → `INVALID_INPUT` with the M4 message pointing to `babelith jobs retry <job>`.
  - Extend `retry_job`'s stale check so it also resets `fit` when a fitted WAV is missing (generalize `tts_takes_intact` to `outputs_intact(session, ws, task)` for `tts` and `fit`). The `try_cache_hit` donor check uses the same function.
  - The `fit` hook runs inside the commit transaction. `reset_tasks` must not touch the task being committed, so reset `fit` after it is marked succeeded, in the same hook.
- [ ] **Step 4: Run** `tests/integration/test_worker_fit.py tests/integration/test_worker_dub.py tests/unit/test_dub_report.py`. Expected: all pass.
- [ ] **Step 5: Commit.** `feat(fit): fit stage with per-take level, fit issues and automatic re-fit rounds`

### Task 5: `mix` executor and dub report

**Files:**
- Create: `tests/integration/test_mix.py`.
- Modify:
  - `application/dub_stages.py`: `run_mix`, registered with roles `dub_track` (flac) and `dub_report` (json);
  - `dub/report.py`: `build_dub_report` gains a fit block;
  - `timeline/placement.py`: `render_timeline` gets `mix_overlaps: bool = False`; when True, overlapping clips are summed (int32 accumulate, clipped) instead of truncated, and still counted.
  - Remove every `xfail` marker added in Task 1.

**Interfaces:**
- Consumes: `FitDoc` (Task 4), `measure_loudness`, `build_loudnorm_args`, `integrated_loudness` (Task 3), `render_timeline`.
- Produces:
  - stage `mix`: `dub_track.flac` (stereo 48 kHz) + `dub_report.json`. `MIX_ALGO_VERSION = 1`.
  - Report additions:
    - `fit: {tempo_applied, shifted, over_window, fast_speech, refit_units, tempo_p50, tempo_p90, max_tempo}`;
    - `loudness: {input_i, output_i, output_tp, target_i, target_tp, normalized: bool}`;
    - `overlaps`, `sample_rate`, `channels`, `duration_ms`.
  - `dub_track_path(session, ws, job) -> Path | None` in `application/exports.py`: the `mix` output, or None.

- [ ] **Step 1: Write failing tests.**
  - `test_mix_track_length_and_loudness` (`ffmpeg`, fake job on `audio_1min`):
    - the `dub_track.flac` frames == `ms_to_sample(audio_duration_ms, 48000)`;
    - 2 channels;
    - `integrated_loudness` −16 ± 1.0;
    - the report `loudness.normalized` is True.
  - `test_silent_track_skips_loudnorm` (Review Focus 1):
    - every take forced to fail (fake `empty_on` all) and the `TTS_FAILED` blockers accepted;
    - `mix` succeeds, the track is all zeros with the exact length;
    - `normalized` is False.
  - `test_overlap_summed_and_counted`: an accepted over-window item → `overlaps ≥ 1`, and no sample is lost (the clip energy is present after its neighbour's start).
  - `test_job_completes_end_to_end`: the M4 worker tests un-xfailed pass; the job ends `completed` or `completed_with_warnings`.
- [ ] **Step 2: Run, watch them fail.** `uv run pytest tests/integration/test_mix.py -q -p no:cacheprovider`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `run_mix`:
    1. `render_timeline(clips at placed_start_ms, audio_duration_ms, mono.wav, 48000, mix_overlaps=True)`;
    2. `measure_loudness`;
    3. if `input_i` is finite, the second pass to `dub_track.flac`; otherwise FFmpeg converts the mono silence to stereo FLAC with no filter;
    4. the report.
  - `accept_issue` comes in Task 6. For the silent-track test, set the issues' status in the DB directly and note it in a comment.
- [ ] **Step 4: Full suite.** `uv run pytest -m "ffmpeg or not ffmpeg" -q -p no:cacheprovider`. Expected: exit 0, no `xfail` left from Task 1 (`\grep -rn "Task 4–5" tests` prints nothing).
- [ ] **Step 5: Commit.** `feat(mix): streamed timeline, two-pass loudnorm dub track and fit report`

### Task 6: Accepting issues

**Files:**
- Modify:
  - `application/issues.py`: `accept_issue`;
  - `application/tasks.py`: `update_job_completion` recomputes `needs_review` → completed* when no blocker is open;
  - `cli/jobs_cmd.py`: `jobs accept`; `jobs issues` shows the status and the reason.
- Test: `tests/integration/test_issues.py`, `tests/integration/test_cli_jobs.py`.

**Interfaces:**
- Produces:
  - `accept_issue(session, job_id: str, issue_id: str, reason: str) -> ReviewIssue`:
    - unknown issue or another job's issue → `INVALID_INPUT` (exit 2);
    - empty reason → `INVALID_INPUT`;
    - already accepted → returns it unchanged.
    - It sets `status="accepted"`, `resolution=reason`, emits event `issue_accepted {issue_id, code}` (no reason) and calls `update_job_completion`.
  - CLI: `babelith jobs accept <job> <issue_id> --reason "…"` prints `<job>: <state>`.

- [ ] **Step 1: Write failing tests.**
  - `test_accept_blocker_completes_job`: a finished job in `needs_review` with one blocker → accept → `completed_with_warnings` if warnings are open, else `completed`.
  - `test_accept_requires_reason`.
  - `test_accept_other_jobs_issue_refused`.
  - `test_reason_not_in_events`: the event payload has no `reason`.
  - CLI: `test_jobs_accept_exit_codes`: 0 / 2 (unknown id) / 2 (empty reason); `jobs issues --json` shows `status` and `resolution`.
- [ ] **Step 2: Run, watch them fail.** `uv run pytest tests/integration/test_issues.py tests/integration/test_cli_jobs.py -q -p no:cacheprovider`. Expected: FAIL.
- [ ] **Step 3: Implement.** `needs_review` must be recomputable: in `update_job_completion`, treat `needs_review` as non-terminal for the flavour branch (all tasks succeeded → recompute). `completed*` stays terminal. Swap the direct DB status edits of Task 5's silent-track test for `accept_issue`.
- [ ] **Step 4: Run** the same tests plus `tests/integration/test_mix.py`. Expected: pass.
- [ ] **Step 5: Commit.** `feat(issues): accept an issue with a recorded reason`

### Task 7: MKV mux, manifest and export

**Files:**
- Create:
  - `src/babelith/export/manifest.py`;
  - `src/babelith/domain/iso639.py`;
  - `tests/integration/test_export_m5.py`.
- Modify:
  - `src/babelith/export/mux.py`: `MuxPlan`, `build_mux_args(plan)`, `mux(plan, out_path) -> MuxResult`;
  - `scripts/m0/e2e.py`: adapt it to the new signature;
  - `application/exports.py`: dub export;
  - `cli/export_cmd.py`;
  - `tests/fixtures/media.py`: new fixtures;
  - `tests/integration/test_mux.py`.

**Interfaces:**
- Produces:
  - `iso639_2(bcp47: str) -> str` (Global Constraints map).
  - `MuxPlan` (frozen):
    - `source: Path`, `video: bool`, `original_audio_index: int`, `original_language: str`;
    - `dub_audio: Path`, `dub_codec: Literal["flac","aac"]`, `dub_offset_ms: int`;
    - `subtitles: list[SubtitleTrack]`;
    - `dropped: list[str]` (e.g. `"audio:2 (eng)"`, `"subtitle:3"`, `"attachment:4"`).
  - `plan_mux(probe: ProbeResult, media: MediaAsset, dub_audio, subtitles, codec, offset_ms, source_language) -> MuxPlan`.
  - `MuxResult`: `path`, `streams: list[dict]`, `video_hash: str | None`, `dub_duration_ms`, `original_duration_ms`.
  - `mux(plan, out_path)`:
    - writes `<out>.partial.mkv`;
    - verifies (Global Constraints: kinds, languages, packet hash, duration ±100 ms);
    - `os.replace`;
    - removes the partial file on any failure;
    - `FileExistsError` if `out_path` exists.
  - `build_manifest(...) -> dict` with:
    - `schema_version: 1`, `job_id`, `revision`, `profile`, `engines`;
    - `source {path_name, sha256}`;
    - `files [{name, sha256, bytes}]`;
    - `streams`, `dropped`;
    - `accepted_issues [{id, code, unit_key, reason}]`;
    - `checks {video_copy, duration_ms_delta, source_unchanged}`.
  - `export_job` for dub jobs:
    - refuses open blockers (exit 4);
    - refuses a changed source (exit 2);
    - mode `full`: MKV + SRT/VTT + manifest;
    - mode `audio`: `.<target>.dub.flac` + SRT/VTT + manifest;
    - legacy M4 jobs (no `mix`): the old preview behaviour.
  - `write_group` is used for the sidecars. The MKV is produced inside the group's reserved stem, so the `-N` suffix applies to the whole group.

- [ ] **Step 1: Write failing tests.**
  - `test_mux.py`:
    - `test_build_args_maps_and_metadata`: the args contain `-nostdin`, `-n`, `-c:v copy`, `-map_chapters 0`, `-itsoffset`, `language=por`, `title=Dublado PT-BR`, disposition default on the dub, and never `-y`.
    - `test_dub_aligned_with_delayed_audio` (Review Focus 2): with `video_delayed_audio`, the MKV dub stream's start time equals the original audio's within 20 ms.
    - `test_extra_streams_dropped_and_listed`: new fixture `video_two_audio_chapters` (2 audio streams + 1 chapter) → `dropped == ["audio:2 (und)"]` and the chapter is kept.
    - `test_video_hash_preserved`: `video_packet_hash(mkv) == video_packet_hash(source)`.
    - `test_audio_only_source`: an MKV with no video stream and a warning list entry.
  - `test_export_m5.py` (fake profile, full mode, new fixture `video_lesson_1min`: 60 s testsrc at 10 fps + the `audio_1min` tone as AAC):
    - `test_full_export_produces_verified_mkv`:
      - the files are `.pt-BR.mkv`, `.pt-BR.srt`, `.pt-BR.vtt`, `.<src>.srt`, `.<src>.vtt` and `.pt-BR.manifest.json`;
      - the manifest hashes match the files;
      - `checks.video_copy` is True;
      - `checks.source_unchanged` is True;
      - the source file's sha256 is unchanged.
    - `test_audio_mode_exports_flac_sidecar`.
    - `test_open_blocker_refuses_export`: exit 4 via the CLI; after `jobs accept`, the export succeeds and the manifest lists the accepted issue with its reason.
    - `test_changed_source_refused`: copy the source, import the copy, run, then append a byte to it → exit 2, nothing written.
    - `test_second_export_never_overwrites_and_failure_leaves_nothing` (Review Focus 5):
      - export twice → `-2` names, and the first MKV's bytes are unchanged;
      - then monkeypatch the mux to raise after FFmpeg → no `.partial` and no new group file.
- [ ] **Step 2: Run, watch them fail.** `uv run pytest tests/integration/test_mux.py tests/integration/test_export_m5.py -q -p no:cacheprovider -m "ffmpeg or not ffmpeg"`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The source language comes from `job.source_locale`, or the detected locale for `auto`, in the merge transcript.
  - The dub offset is the `UtterancesDoc.timeline_offset_ms`.
  - For AAC add `-b:a:1 192k`.
  - CLI warnings in PT-BR: dropped streams, no video, legacy preview.
  - `--json` output adds `manifest` and `dropped`.
- [ ] **Step 4: Run** the same command, then the full suite. Expected: exit 0.
- [ ] **Step 5: Commit.** `feat(export): verified MKV mux, audio sidecar, manifest and blocker gate`

### Task 8: E2E, gate tooling, docs

**Files:**
- Create:
  - `tests/e2e/test_m5_cli_e2e.py`;
  - `src/babelith/bench/m5_gate.py`;
  - `scripts/m5/gate_run.ps1`;
  - `scripts/m5/gate_report.py`;
  - `docs/runbooks/m5-export.md`;
  - `docs/benchmarks/M5.md`.
- Modify: `docs/STATUS.md` (history: "M4 merged (PR #4)"), `README.md`, `docs/runbooks/m4-dublagem.md` (the preview is replaced by the dub track for new jobs).
- Test: `tests/unit/test_m5_gate.py`.

**Interfaces:**
- Produces:
  - `m5_gate.collect(session, ws, job_id, export_paths) -> dict` and `render_markdown(snapshot) -> str`.
  - Checks:
    - `mkv_streams`: video + 2 audio + 2 subtitles with languages;
    - `video_copy`: manifest check plus a recomputed packet hash;
    - `duration`: |dub − original| ≤ 100 ms;
    - `no_unapproved_overlap`: the report has `overlaps == 0` or every overlap item has an accepted issue;
    - `no_open_blockers`;
    - `source_unchanged`;
    - `loudness`: output −16 ± 1 LU and TP ≤ −1 dBTP + 0.3 (re-measured with `integrated_loudness`).
  - Metrics: wall time of `fit`, `mix` and export; refit rounds and units; tempo p50/p90.

- [ ] **Step 1: Write failing tests.**
  - `test_m5_cli_e2e.py` (`ffmpeg`, fake profile, `video_lesson_1min`): `import` → `jobs create --mode full` → `worker run --until-idle` → `export --json`.
    - exit 0;
    - the MKV passes `m5_gate.collect` with every check PASS;
    - `test_kill_mid_tts_then_fit_and_mix_once`: kill the worker during `tts`, as in M4 (fake `delay_ms`), then restart. `fit` and `mix` each succeed exactly once, and the export passes.
  - `test_m5_gate.py`: synthetic snapshots → a PASS/FAIL per check; the markdown lists every check.
- [ ] **Step 2: Run, watch them fail.** `uv run pytest tests/e2e/test_m5_cli_e2e.py tests/unit/test_m5_gate.py -q -p no:cacheprovider`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `gate_run.ps1`: same shape as `scripts/m4/gate_run.ps1`, `PYTHONIOENCODING=utf-8`, mode `full`, EN and ZH samples. It writes `logs/m5-gate-<job>.md`.
  - The runbook covers:
    - the fit policy and its issues (`DUB_OVER_WINDOW` blocker, `DUB_FAST_SPEECH`);
    - `jobs accept`;
    - the export layout and manifest;
    - the dropped streams;
    - the tolerances.
  - `M5.md`: `NOT_RUN` on GPU, plus the fake rehearsal result (run `gate_run.ps1 -ProfileName fake` on a short workspace path and paste the checks).
  - `STATUS.md`: M5 on branch `m5-mix-mkv`, the gate table, verification numbers, next steps.
- [ ] **Step 4: Full verification.**
  - `uv run pytest -m "ffmpeg or not ffmpeg"; echo "exit=$?"`;
  - `uv run ruff check; echo "exit=$?"`;
  - `uv run ruff format --check; echo "exit=$?"`;
  - `uv run pyright; echo "exit=$?"`.

  Expected: all exit 0, except the known flaky `test_lock`, which is reported by name. Skipped tests are reported.
- [ ] **Step 5: Commit.** `docs(m5): gate runner, runbook, benchmarks and status`
