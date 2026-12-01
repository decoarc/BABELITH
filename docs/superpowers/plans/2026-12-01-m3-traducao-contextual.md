# M3 — Tradução contextual Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** turn the M2 transcript into faithful PT-BR subtitles. The source is EN or ZH. The pipeline segments into sentences, translates by checkpointed batches with Hy-MT2 in a persistent runtime, validates each unit (coverage, script, duplication, numbers, glossary) and generates original and target cues as SRT/VTT. The "legendas" mode is usable end to end: `export` writes sidecars to the exports folder.

**Architecture:** the M2 pipeline continues as follows (mode `subtitles`; `audio`/`full` also stop here until M4):

```
merge_transcript → segment_sentences → translate × N batches → build_subtitles
```

- **`segment_sentences`** is a deterministic CPU stage. It produces `SentenceUnit`s and, on success, expands the `translate:batch:NNNN` tasks (the same mechanism as `plan_chunks`).
- **`translate`** runs in the persistent runtime `runtimes/hy_mt2/hy_engine.py` (JSONL, model loaded once per stage). It validates and retries in the core, and its issues come from the artifact, via the `after_success` hook.
- **`build_subtitles`** (CPU) distributes cues per unit and writes the SRT/VTT for the source and the target.

**Tech Stack:**
- core: as in M2;
- runtime `runtimes/hy_mt2`: torch 2.11 cu128, transformers 5.x and bitsandbytes (nf4), with the existing `uv.lock`.

**Spec:** `docs/SPEC.md` §5.3, §5.4, §6.2, §6.3, §7.1, §8.3, §13 (M3), §14. Prior decisions: `docs/adr/0004-m2-asr-pipeline.md`, `docs/benchmarks/M0.md` §2.3 and §6.

## Global Constraints

- **Weights already in `<workspace>/models`; no download:**
  - `hy-mt2-7b`, revision `9b0eb4e8f001def3e5ff6469a0ac96fdb39ec223` (nf4);
  - `hy-mt2-1.8b`, revision `9a341cd1b679d3efd23b46e847b01745a71ed792`.
- **`trust_remote_code=False`:** the `config.json` has no `auto_map`. Spec §6.4: reviewed per model.
- **Hy-MT2 prompts:** copied from the model card (Default Translation + Terminology). The card's "background information" template (contextual) is opt-in via `params.translate.prompt: background`. The default is `default`, validated in M0 without duplications.
- **Sampling:** the card's (temperature 0.7, top_p 0.6, top_k 20, repetition_penalty 1.05) with a fixed `seed` (1234) that goes into the fingerprint. Retries use `seed + attempt`.
- **Never invent a missing translation.** A unit without a valid translation after retries gets `translated_text = null` and a `TRANSLATION_MISSING` issue with severity `blocker`, so the job ends `needs_review`. It stays out of the target SRT.
- **Sentences:**
  - pause ≥ 700 ms;
  - fragment < 1 s (or < 3 words / 6 CJK characters) is merged into its nearest neighbour;
  - maximum 15 s.
  - Invariant: the concatenation of the units' texts reproduces the non-excluded `text_normalized`, without loss or duplication.
- **Cues:**
  - 2 lines, 42 characters per line (PT-BR/EN), 16 per line (ZH);
  - alert above 17 cps;
  - target duration 1–7 s;
  - extension up to 1 s into the gap;
  - never cut text, never cross the unit boundaries, never overlap the next cue.
- **Sidecars:** SRT and VTT, UTF-8, LF. They go to `exports/<curso>/<mídia>/<locale>/r<rev>/`, never next to the original and never overwriting (M2 helper).
- **Lesson text never goes to logs/events/error messages** (`validation_summary`, counts and ids only). Issues can carry an excerpt (local DB only).
- **Long/GPU jobs** run in the user's terminal (the M3 gate script). Verification without `rtk`, checking the exit code.

## Review Focus

1. **Model output that is not a translation:**
   - empty;
   - still in the source script (CJK in a PT-BR target);
   - a duplicated unit (length > 3× the expected one);
   - an explanation added before or after the text.

   Expected: retry with a new seed, then a visible issue. Never silent text (Tasks 3 and 4).
2. **Sentence segmentation on unpunctuated Chinese and on long segments:** no character lost or duplicated, CJK not joined with a space, 15 s respected (Task 2).
3. **Re-planning after a batch failure, cancel or kill mid-translation:**
   - completed batches are not redone;
   - repeating the expansion is a no-op;
   - another target reuses ASR, sentences and merge (Tasks 2, 4 and 8).
4. **Cues:**
   - a long unit (3 lines' worth) becomes several cues inside the unit window;
   - a very short unit is extended without overlapping the next cue;
   - CJK is never split in the middle of a grapheme;
   - a 30-character word is never truncated (Task 6).
5. **Glossary or language not supported by the engine** (e.g. `--source ja`, or a glossary in the wrong locale): a clear error when the job is created (`UNSUPPORTED_LANGUAGE` exit 2 / `INVALID_INPUT`), not in the middle of the queue (Task 1).

---

## File Structure

| File | Responsibility |
|---|---|
| `docs/adr/0005-m3-translation.md` | DAG M3, units = sentences, batches as checkpoints, validation/retry, missing → blocker, prompts, cues |
| `config/engines.yaml`, `config/profiles/*.yaml`, `config/glossaries/*.yaml` | `hy_mt2`, `fake_mt`, `translate` params, glossary per profile, 3 new ZH terms |
| `src/babelith/engines/contracts.py`, `engines/registry.py` | `ModelSpec.marker`, `TranslateBatchRequest`, `TranslateBatchResult` |
| `src/babelith/application/jobs.py`, `cli/jobs_cmd.py` | `--glossary`, language validation at job creation |
| `src/babelith/text/sentences.py` | M3 version: input is `TranscriptSegment`, CJK rules, invariant |
| `src/babelith/translate/units.py` | `SentencesDoc`, batches, context per unit |
| `src/babelith/translate/validate.py` | per-unit validation (pure), retry decision |
| `src/babelith/translate/doc.py` | `TranslationDoc` (batch artifact) and `issues_from_translation` |
| `src/babelith/subtitles/cues.py`, `subtitles/vtt.py`, `subtitles/srt.py` | cue distribution, line breaks, VTT |
| `src/babelith/application/planning.py`, `expansion.py`, `stages.py`, `worker.py` | new stages, generalized expansion, executors, fingerprints |
| `src/babelith/runtimes/fake/fake_mt.py` (`runtimes/fake/fake_mt.py`) | deterministic fake translator with injected failures |
| `runtimes/hy_mt2/hy_core.py`, `runtimes/hy_mt2/hy_engine.py` | prompts and helpers (pure) and the persistent runtime |
| `src/babelith/application/exports.py`, `cli/export_cmd.py` | SRT/VTT sidecars, source and target |
| `scripts/m3/gate_run.ps1`, `scripts/m3/review_sheet.py`, `src/babelith/bench/m3_gate.py` | gate on the real EN/ZH samples, human review sheet |
| `docs/runbooks/m3-legendas.md`, `docs/benchmarks/M3.md`, `docs/STATUS.md`, `README.md` | operation and evidence |

---

### Task 1: ADR 0005, registry, profiles, glossary and language validation

**Files:**
- Create: `docs/adr/0005-m3-translation.md`
- Modify: `config/engines.yaml`, `config/profiles/{balanced,fast,fake}.yaml`, `config/glossaries/digital-painting-en-zh-ptbr.yaml`, `src/babelith/engines/contracts.py`, `src/babelith/engines/registry.py`, `src/babelith/application/jobs.py`, `src/babelith/application/planning.py`, `src/babelith/cli/jobs_cmd.py`
- Test: `tests/unit/test_registry_models.py`, `tests/integration/test_jobs.py`, `tests/integration/test_cli_jobs.py`

**Interfaces:**
- Produces:
  - `ModelSpec.marker: str = "model.bin"`; `require_model` checks `models_root/dir/marker`. Hy-MT2 uses `marker: config.json`.
  - `engines.yaml`:
    - **`hy_mt2`** (`kind: runtime`, `stage: translate`, `gpu: true`, `runtime: hy_mt2`, `entry: hy_engine.py`, `languages: [en, zh, pt]`, `capabilities: [translate, terminology, background]`), with models `hy-mt2-7b` and `hy-mt2-1.8b`;
    - **`fake_mt`** (`launcher: core`, `runtime: fake`, `entry: fake_mt.py`, model `fake` with `dir ""`).
  - `PROFILE_STAGES = ("extract_audio", "asr", "translate")`.
  - Profile params:
    - `translate: {model, quantization, batch_size: 8, max_new_tokens: 512, seed: 1234, prompt: default, units_per_task: 40}`;
    - `sentences: {pause_ms: 700, min_ms: 1000, max_ms: 15000}`;
    - `subtitles: {max_lines: 2, max_chars: 42, max_chars_cjk: 16, max_cps: 17, min_ms: 1000, max_ms: 7000, extend_ms: 1000}`;
    - `glossary: <id>` (top-level param key `glossary: {id: ...}`).
    - balanced → `hy-mt2-7b` nf4; fast → `hy-mt2-1.8b` `none`; fake → `fake_mt`.
  - `JobRequest.glossary_id: str | None = None` (part of `request_hash`). The profile's glossary is used when `None`, and `"none"` disables it. The snapshot gains `glossary: {id, version, locale, content_hash, entries}`.
  - `check_languages(engines, source_locale, target_locale) -> None`. It raises `BabelithError(UNSUPPORTED_LANGUAGE)`, mapped to exit 2 in `cli/common._INVALID`, when the language prefix (`zh`/`en`/`pt`) is not in `languages` of the `asr` (source, except `auto`) or `translate` (source and target) engine.
  - A glossary whose `locale` ≠ target → `INVALID_INPUT` "glossário … é para <locale>".
  - CLI `jobs create --glossary ID`.
  - Glossary gains (user-editable data, marked `notes: proposto no M3, revisar`):
    - `线稿` → `lineart (desenho de linhas)`;
    - `立绘` → `ilustração de personagem`;
    - `故事版` → `storyboard`.

- [ ] **Step 1: ADR 0005** (PT-BR, numbered decisions):
  1. Expanded DAG after `segment_sentences` (`translate:batch:NNNN`, 40 units/task as checkpoint).
  2. Translation unit = `SentenceUnit` (1:1). Grouping into larger semantic units is deferred until measured.
  3. Hy-MT2 with card templates. Context is read-only, via the `background` template, opt-in until measured.
  4. Validation and retry: 2 retries with a new seed; persisting failure → `null` + blocker `TRANSLATION_MISSING`. Numbers/glossary → warning `TRANSLATION_CHECK`; duplication/script → retry and then a blocker.
  5. Cues per unit anchored at internal segment boundaries (the transcript has no internal VAD; word timestamps are off).
  6. Subtitle mode: SRT+VTT original and target, exported as sidecars; bilingual SRT is deferred.
  7. Language validated at job creation.
  8. Deferrals: LLM punctuation restoration for ZH, contextual LLM review, ASS, bilingual, `UnitEdit`/editing (M7).
- [ ] **Step 2: Failing tests**
  - `test_registry_models.py`: `test_hy_mt2_registered_with_config_marker` (`require_model(desc, "hy-mt2-7b", root)` with `config.json` → ok; without it → `MODEL_NOT_INSTALLED`).
  - `test_jobs.py`:
    - `test_unsupported_source_language_rejected` (`ja` → `UNSUPPORTED_LANGUAGE`);
    - `test_glossary_from_profile_in_snapshot` (id, version, content_hash present);
    - `test_glossary_override_and_none`;
    - `test_glossary_locale_mismatch_rejected`;
    - `test_balanced_requires_hy_mt2_weights` (with large-v3 present and hy absent → `MODEL_NOT_INSTALLED`).
  - `test_cli_jobs.py`: `test_create_with_unsupported_language_exit2`.
- [ ] **Step 3:** run → FAIL.
- [ ] **Step 4:** implement.
- [ ] **Step 5:** `uv run pytest tests/unit/test_registry_models.py tests/integration/test_jobs.py tests/integration/test_cli_jobs.py -q` → PASS (the `test_jobs` that check the DAG shape get updated in Task 2; meanwhile `xfail(strict=True)` + ruling).
- [ ] **Step 6:** commit `feat(m3): translation engines, profiles, glossary selection, language validation; ADR 0005`.

### Task 2: `segment_sentences` and batch expansion

**Files:**
- Modify: `src/babelith/text/sentences.py`, `src/babelith/application/planning.py`, `src/babelith/application/expansion.py`, `src/babelith/application/stages.py`, `src/babelith/application/worker.py` (fingerprint)
- Create: `src/babelith/translate/__init__.py`, `src/babelith/translate/units.py`
- Test: `tests/unit/test_sentences.py`, `tests/unit/test_translate_units.py`, `tests/integration/test_expansion.py`

**Interfaces:**
- Consumes: `TranscriptDoc` (M2); `expand_chunks` (M2) as the model to follow.
- Produces:
  - `segment_sentences(segments: Sequence[SentenceInput], locale, pause_ms=700, max_ms=15000, min_ms=1000) -> list[SentenceUnit]`.
    - `SentenceInput` = `(segment_id, start_ms, end_ms, text)`, from the non-excluded segments with non-empty `text_normalized`.
    - `SentenceUnit` gains `segment_ids: list[str]`; `id = f"sen_{ordinal:05d}"`.
    - Short-fragment rule: `dur < min_ms` **or** (non-CJK `< 3 words` / CJK `< 6 characters`).
    - CJK is joined without a space; other locales with a single space.
  - `SentencesDoc` (pydantic, `extra=forbid`): `schema_version: 1`, `job_id`, `locale`, `transcript_sha256`, `params`, `units: [{id, ordinal, segment_ids, start_ms, end_ms, text, split_reason, segment_bounds: [[start,end],...]}]`.
  - `batches(doc: SentencesDoc, units_per_task: int) -> list[tuple[int, list[str]]]` (ordinal, unit ids).
  - `context_for(doc, unit_id, before=2, after=1) -> tuple[list[str], list[str]]`.
  - `PIPELINE_M3` (`planning.py`):

    ```
    … merge_transcript
      → segment_sentences (CPU, params "sentences")
      → translate (dynamic, unit "batch:NNNN", params "translate")
      → build_subtitles (CPU, params "subtitles"; depends on merge_transcript, segment_sentences
        and, after expansion, every translate)
    ```

    `DYNAMIC_STAGES = {"asr", "translate"}`.
  - `expand_batches(session, sent_task, doc, units_per_task) -> int`: idempotent, keyed by the number of batches and the `segment_sentences` task already linked. It creates `translate` with dependencies `[segment_sentences]` and `build_subtitles → each translate`, and updates `progress_total`.
    - An expansion already present with a different count gives `INVALID_OUTPUT`.
    - A new table is avoided: the identity is `(job, stage=translate, unit_key)`, unique by the existing constraint.
  - `after_success` for `segment_sentences` → `expand_batches`.
  - Fingerprint of `segment_sentences`: transcript hash + params `sentences`.
  - `build_subtitles` does not exist before the expansion and is created in `plan_tasks`. The merge from M2 stays the same.
- [ ] **Step 1: Failing tests:**
  - `test_sentences.py` (rewritten for `SentenceInput`):
    - `test_split_on_punctuation_and_join_no_loss`;
    - `test_cjk_without_punctuation_splits_on_pause_no_space`;
    - `test_short_fragment_by_words_merged`;
    - `test_max_duration_split_at_largest_gap`;
    - `test_invariant_concat_equals_input` (property-based over 200 random seeds: `"".join` for zh / `" ".join` for en of the units' texts == same join of the inputs);
    - `test_single_segment_longer_than_max_kept_whole` (no internal timestamps → one unit, `split_reason="max_duration"` not applied, documented).
  - `test_translate_units.py`: `test_batches_cover_all_units_in_order`, `test_context_window_crosses_batches`, `test_doc_roundtrip`.
  - `test_expansion.py`:
    - `test_initial_m3_pipeline` (extract, plan, merge, segment_sentences, build_subtitles);
    - `test_expand_batches_idempotent`;
    - `test_build_subtitles_waits_for_all_translate`;
    - `test_cache_hit_of_segment_sentences_still_expands`.
- [ ] **Step 2:** FAIL. **Step 3:** implement. Update the expectations of the `test_jobs`/`test_worker` that count tasks (rulings).
- [ ] **Step 4:** `uv run pytest -m "ffmpeg or not ffmpeg" -q` → PASS. Worker/e2e tests that need `translate`/`build_subtitles` get `xfail(strict=True, "executores M3 pendentes")` until Task 7, with a ruling.
- [ ] **Step 5:** commit `feat(m3): sentence segmentation stage and translate batch expansion`.

### Task 3: Translation contract, unit validation and fake runtime

**Files:**
- Modify: `src/babelith/engines/contracts.py`, `src/babelith/quality/checks.py` (reuse)
- Create: `src/babelith/translate/validate.py`, `src/babelith/translate/doc.py`, `runtimes/fake/fake_mt.py`
- Test: `tests/unit/test_translate_validate.py`, `tests/unit/test_translation_doc.py`, `tests/integration/test_fake_mt.py`

**Interfaces:**
- Produces:
  - `TranslateBatchRequest(_Contract)`: `schema_version: 1`, `kind: "translate"`, `source_locale`, `target_locale`, `units: list[{id, text, context_before: list[str], context_after: list[str]}]`, `glossary: list[{source, preferred}]`, `params: dict`, `attempt: int`, `output_path`.
  - `TranslateBatchResult`: `schema_version: 1`, `engine_id`, `model_id`, `model_revision`, `prompt_template`, `load_s`, `infer_s`, `units: list[{id, text}]`.
  - `UnitVerdict` (`translate/validate.py`): `ok: bool`, `retry: bool`, `codes: list[str]`, `detail: str` (no text).
  - `validate_unit(source: str, translated: str | None, source_locale, target_locale, glossary) -> UnitVerdict`:
    - `EMPTY` (retry);
    - `WRONG_SCRIPT`: target pt/en and > 20 % of the letters are CJK (retry);
    - `LENGTH_RATIO`: target characters / source characters outside [0.2, 4.0] for EN→PT, and outside [0.5, 8.0] for ZH→PT (characters vs CJK characters) (retry);
    - `NUMBER_MISSING`/`NUMBER_ADDED`/`GLOSSARY_MISSING`: warning, no retry (reuses `check_translation`);
    - `EXPLANATION`: starts with a `Here is`/`Tradução:`/`翻译` prefix or contains a line break while the source has none (retry).
  - `validate_batch_ids(request_ids, result_ids) -> list[str]` (missing, extra, duplicated).
  - `TranslationDoc` (`translate/doc.py`): `schema_version: 1`, `batch_ordinal`, `source_locale`, `target_locale`, `glossary_hash`, `engine`, `units: [{id, source_text, translated_text: str | None, attempts, codes: list[str], status: "ok"|"warning"|"missing"}]`.
  - `issues_from_translation(doc) -> list[IssueSpec]`:
    - `missing` → `TRANSLATION_MISSING` blocker;
    - `warning` → `TRANSLATION_CHECK` warning (detail = codes + numbers/terms, no text in the message; the excerpt is the source text).
  - `fake_mt.py` (stdlib, `rt_protocol`): deterministic, always valid by default. It returns `f"tradução {id}"`, followed by the numbers of the source text and the `preferred` terms of the glossary entries that occur in it, so it passes `validate_unit`. Behaviours: `empty_on: [unit_id]`, `cjk_on`, `duplicate_on`, `drop_numbers_on`, `explain_on` (lists of unit ids) and `fail_attempts: n` (the injection applies only to the first n attempts; default: every attempt).
- [ ] **Step 1: Failing tests:**
  - `test_translate_validate.py`, one test per code above. Also:
    - `test_valid_translation_ok`;
    - `test_numbers_written_out_are_warning_not_retry`;
    - `test_ids_mismatch_reports_missing_extra_duplicate`.
  - `test_translation_doc.py`: `test_missing_is_blocker_issue_with_excerpt`, `test_warning_issue_message_has_no_translated_text`.
  - `test_fake_mt.py`: `test_fake_mt_translates_and_injects` (supervisor + fake_mt, a 3-unit batch, `empty_on` honoured on attempt 1 only when `fail_attempts=1`).
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS. **Step 5:** commit `feat(translate): batch contract, unit validation, translation doc, fake MT runtime`.

### Task 4: `translate` executor with retry and issues

**Files:**
- Modify: `src/babelith/application/stages.py`, `src/babelith/application/expansion.py` (hook), `src/babelith/application/worker.py` (fingerprint: glossary hash, target, model, prompt, seed)
- Test: `tests/integration/test_worker_translate.py`

**Interfaces:**
- Consumes: Tasks 2 and 3.
- Produces:
  - `run_translate(ctx) -> StageOutcome`:
    1. reads `SentencesDoc` and the batch from `ctx.task.unit_key`;
    2. builds the request (context comes from `context_for`; only with `prompt: background` is it used by the runtime);
    3. sends it, validates the IDs, and runs `validate_unit` per unit;
    4. re-sends **only** the units with `retry` (`attempt+1`, max 2 retries) in the same runtime;
    5. writes `TranslationDoc` (output `translation_batch`).
  - Metrics: `units`, `retried`, `missing`, `warnings`, `infer_s`, `chars_in`, `chars_out`.
  - Structural failure of the whole batch (invalid JSON, wrong IDs on every attempt) → `INVALID_OUTPUT` (task retry by the M1 policy).
  - `STAGE_OUTPUT_ROLES["translate"] = {"translation_batch"}`.
  - Hook: `after_success` for `translate` → `sync_unit_issues(session, ws, task)` with `unit_key = task.unit_key`: clear+open, the same pattern as M2.
  - Translate fingerprint: hashes of `sentences` + batch unit_key + `target_locale` + `glossary.content_hash` + model/revision + params `translate` (includes `seed`, `prompt`).
- [ ] **Step 1: Failing tests** (`test_worker_translate.py`, fake profile, ZH and EN fixtures generated via fake ASR):
  - `test_all_units_translated_in_batches_one_load` (one load of `fake_mt`; `units_per_task` 2 in the test profile);
  - `test_empty_then_ok_is_retried_without_issue`;
  - `test_persistent_cjk_output_becomes_missing_blocker` (job `needs_review`);
  - `test_number_drop_is_warning_issue`;
  - `test_change_target_reuses_asr_and_sentences` (Review Focus 3: second job with target `en` → `asr`, `merge_transcript`, `segment_sentences` all as cache hits, zero `asr` attempts executed);
  - `test_kill_mid_translate_resumes_without_redoing_batches` (in-process: `fail_attempts` → `crash_on` reused; or `delay_ms` + CLI subprocess as in the M2 e2e).
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS + full suite. **Step 5:** commit `feat(translate): translate executor with unit validation, retries and review issues`.

### Task 5: Persistent Hy-MT2 runtime

**Files:**
- Create: `runtimes/hy_mt2/hy_core.py` (pure: prompts, language names, glossary filtering, output cleaning), `runtimes/hy_mt2/hy_engine.py`
- Keep: `runtimes/hy_mt2/run_translate.py` (M0 harness)
- Create: `scripts/m3/smoke_mt.py`
- Test: `tests/unit/test_hy_core.py`, `tests/integration/test_hy_runtime.py` (marks `gpu`, `models`, `slow`; skipped without CUDA/weights)

**Interfaces:**
- Produces:
  - `hy_core.build_prompt(text, src_locale, tgt_locale, glossary, template="default", context_before=(), context_after=()) -> str`: card templates (copied from M0 `run_translate.py`; `background` = the card's "Structured Data 2", with background = context before + after joined).
  - `hy_core.target_name(tgt_locale, prompt_lang)`.
  - `hy_core.clean_output(text) -> str`: strip and drop a single pair of surrounding quotes. It does **not** remove explanations; that is the validator's job.
  - `hy_engine.py`:
    - `load`: tokenizer + model (`trust_remote_code=False`, nf4 via `BitsAndBytesConfig` when `quantization == "nf4"`), `device_map="cuda:0"`. It answers `{engine_version: transformers.__version__, model_id, load_s, vram_mb}`.
    - `handle` (`kind: translate`): batches of `batch_size`, `torch.manual_seed(seed + attempt)`, progress per batch; OOM → `EngineFailure("OOM")`.
  - `smoke_mt.py --model hy-mt2-7b --units 20 --lang zh`: takes the first sentences of a real transcript from the workspace (or a fixed list of 5 EN/ZH sentences when none exists), runs through `EngineRuntime`, and prints coverage, time and VRAM (user terminal).
- [ ] **Step 1: Failing tests:** `test_hy_core.py`:
  - `test_zh_prompt_uses_chinese_names_and_terms`;
  - `test_en_prompt_matches_card_text`;
  - `test_glossary_only_matching_terms`;
  - `test_background_template_contains_context_not_as_instruction` (the context goes into the `[Background Information]` block, verbatim);
  - `test_clean_output_strips_quotes_only`.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** unit tests PASS; `test_hy_runtime.py` with `pytest -m gpu` **in the user's terminal** (delivered command).
- [ ] **Step 5:** commit `feat(runtime): persistent Hy-MT2 translation engine`.

### Task 6: Cues, line breaks and VTT

**Files:**
- Create: `src/babelith/subtitles/cues.py`, `src/babelith/subtitles/vtt.py`
- Modify: `src/babelith/subtitles/srt.py` (multi-line cues)
- Test: `tests/unit/test_cues.py`, `tests/unit/test_vtt.py`, `tests/unit/test_srt.py`

**Interfaces:**
- Produces:
  - `CueLimits` (dataclass with the Global Constraints defaults; `for_locale(locale)` picks `max_chars_cjk` for zh).
  - `wrap_lines(text, max_chars, cjk: bool) -> list[str]`:
    - breaks at spaces (non-CJK) or between graphemes (CJK, never inside a surrogate/combining character);
    - a word larger than `max_chars` stays whole on its own line (never cut).
  - `split_unit(text, limits, cjk) -> list[str]`: pieces of at most `max_lines` lines. It prefers punctuation, then connectives (`e`, `mas`, `que`, `porque`, `então`, `and`, `but`, `so`, `because`, `，`, `、`), then spaces.
  - `place_cues(unit_start, unit_end, pieces, anchors: list[int], next_start: int | None, limits) -> list[Cue]`:
    - time proportional to characters;
    - each internal boundary snaps to the nearest anchor within ±25 % of the piece's duration;
    - inside `[unit_start, unit_end)`, extended up to `extend_ms` into the gap if `< min_ms`, never ≥ `next_start`.
  - `ReadabilityReport`: `over_cps`, `too_short`, `too_long` (counts, cue ids).
  - `render_vtt(cues) -> str` (`WEBVTT` header, `HH:MM:SS.mmm`, LF).
  - SRT: multi-line cues are kept (`\n` inside the text).
- [ ] **Step 1: Failing tests:**
  - `test_cues.py`:
    - `test_long_unit_becomes_several_cues_inside_window`;
    - `test_short_unit_extended_not_overlapping_next`;
    - `test_cjk_wrap_never_splits_grapheme`;
    - `test_long_word_never_truncated`;
    - `test_boundary_snaps_to_segment_anchor`;
    - `test_text_preserved_exactly_across_cues` (joined pieces == text, whitespace-normalized);
    - `test_over_cps_reported_not_cut`.
  - `test_vtt.py`: `test_vtt_header_and_timestamps`.
  - `test_srt.py`: `test_multiline_cue`.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS. **Step 5:** commit `feat(subtitles): cue distribution, line wrapping, VTT`.

### Task 7: `build_subtitles` stage and job completion

**Files:**
- Modify: `src/babelith/application/stages.py`, `src/babelith/application/expansion.py` (hook), `src/babelith/application/jobs.py` (status outputs)
- Test: `tests/integration/test_worker_translate.py`, `tests/integration/test_worker.py`, `tests/e2e/test_m1_cli_e2e.py`, `tests/e2e/test_m2_cli_e2e.py` (remove the `xfail`s from Task 2)

**Interfaces:**
- Produces:
  - `run_build_subtitles(ctx) -> StageOutcome`:
    - reads `SentencesDoc` + every `translation_batch@batch:NNNN` + `audio_meta` (offset);
    - cues of the source (sentences) and of the target (translated units, `missing` skipped);
    - outputs `subs_source_srt`, `subs_source_vtt`, `subs_target_srt`, `subs_target_vtt`, plus the `subtitles_report` JSON (readability, units without translation);
    - offset applied (`timeline_offset_ms`).
  - Hook: `SUBTITLE_READABILITY` info issue (aggregated: count of cues above cps / too short) when > 0. It does not change the final state.
  - `job_status.outputs` gains the 4 sidecars.
  - The final job state follows the issues: `TRANSLATION_MISSING` → `needs_review`; warnings → `completed_with_warnings`.
- [ ] **Step 1: Failing tests:**
  - `test_job_completes_with_source_and_target_subtitles` (ordering, offset, target text from the fake);
  - `test_missing_unit_absent_from_target_srt_and_job_needs_review`;
  - `test_readability_issue_is_info_and_job_completed`;
  - `test_target_srt_cues_within_unit_windows`.
- [ ] **Step 2:** FAIL. **Step 3:** implement; update the M1/M2 worker/e2e expectations (task count) and remove the `xfail`s. **Step 4:** full suite PASS. **Step 5:** commit `feat(subtitles): build_subtitles stage with source/target SRT and VTT`.

### Task 8: Sidecar export and the subtitle-mode e2e

**Files:**
- Modify: `src/babelith/application/exports.py`, `src/babelith/cli/export_cmd.py`
- Test: `tests/e2e/test_m3_cli_e2e.py`, `tests/integration/test_cli_jobs.py`

**Interfaces:**
- Produces:
  - `export_job(session, ws, job_id, fmt: Literal["srt","vtt","all"]) -> list[Path]`.
    - Writes `<stem>.<src-locale>.<ext>` and `<stem>.<tgt-locale>.<ext>` in `exports/<curso>/<mídia>/<tgt-locale>/r<rev>/`, with `xb` and the `-2` suffix.
    - Requires `build_subtitles` to be `succeeded`, otherwise `JobConflict` (exit 5).
    - A job in `needs_review` exports anyway, printing a warning in the CLI with the number of missing units (exit 0).
  - CLI: `--format srt|vtt|all` (default `all`); `--json` lists the paths.
- [ ] **Step 1: Failing tests** (`test_m3_cli_e2e.py`, real CLI, fake profile with `units_per_task` 2):
  - `test_subtitle_mode_end_to_end_en_and_zh` (import, job, worker, export `all` → 4 files, UTF-8 LF, ordered cues, the target text present);
  - `test_new_target_job_does_not_rerun_asr` (`worker run --json` on the second job: `tasks_succeeded` counts only `translate`/`build_subtitles`, and the ASR attempts stay 1);
  - `test_kill_mid_translation_no_batch_repeated` (two kills, as in the M2 e2e);
  - `test_export_needs_review_warns`.
  - `test_cli_jobs.py`: `test_export_before_subtitles_conflict`.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** full suite PASS. **Step 5:** commit `feat(cli): subtitle sidecar export; M3 e2e`.

### Task 9: Gate tooling, human review sheet, docs

**Files:**
- Create: `src/babelith/bench/m3_gate.py`, `scripts/m3/gate_report.py`, `scripts/m3/review_sheet.py`, `scripts/m3/gate_run.ps1`, `docs/runbooks/m3-legendas.md`, `docs/benchmarks/M3.md`
- Modify: `docs/STATUS.md`, `README.md`
- Test: `tests/unit/test_m3_gate.py`

**Interfaces:**
- Produces:
  - `evaluate_m3_gate(snapshot) -> dict[str, bool]`:
    - `coverage_ids` (every sentence has a translation or a `TRANSLATION_MISSING` issue);
    - `no_unflagged_number_or_glossary_violation` (re-runs `check_translation`; every violation has an issue);
    - `no_loss_in_sentences` (invariant over the transcript);
    - `cues_within_units`;
    - `target_reused_asr` (second job: 0 ASR attempts);
    - `sidecars_exported` (4 files, non-empty, no overwrite).
  - `review_sheet.py <job-id>`: CSV/XLSX-free UTF-8 CSV for human review in Excel (id, time, source, translation, codes, columns `fidelidade 1-5`, `números ok`, `termos ok`, `comentário`). It goes to `<workspace>/review/` (local, out of Git). Spec: "números e glossário revisados".
  - `gate_run.ps1 -Media <en_10min> -Media2 <zh_10min>` (or `-Samples` from the corpus):
    1. for each sample: import, job `balanced` pt-BR, worker;
    2. second job with target `en` (reuse check);
    3. export;
    4. report + review sheet.
- [ ] **Step 1: Failing tests** `test_m3_gate.py`: one per check (pass/fail).
- [ ] **Step 2:** FAIL. **Step 3:** implement and write the docs:
  - runbook: glossary, issues, export, review;
  - `M3.md` skeleton with NOT_RUN;
  - STATUS: M3 gate (automated PASS; GPU + human review NOT_RUN); M2 history: "approved by the user on 2026-12-01 with the 3 h GPU gate NOT_RUN".
- [ ] **Step 4:** full verification (pytest, ruff check, ruff format --check, pyright) with real exit codes.
- [ ] **Step 5:** commit `docs(m3): gate runner, review sheet, runbook, status`.
- [ ] **Step 6 (user):** run `gate_run.ps1` in the terminal, fill in the review sheet, paste the report into `docs/benchmarks/M3.md`.
