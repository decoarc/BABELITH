# STATUS

**Data:** 2026-12-03
**Milestone:** M6 — lote e resiliência (branch `m6-lote-resiliencia`)

**Gate do M6:**
- os itens verificáveis por teste automatizado estão em PASS (perfil `fake`), incluindo a bateria de falhas no nível do curso e o curso inteiro com a rede bloqueada;
- o ensaio do `scripts/m6/gate_run.ps1` com o perfil `fake` passou 8/9 checks; o `offline` foi pulado de propósito no ensaio (`docs/benchmarks/M6.md`);
- o gate real está `NOT_RUN`: curso real com várias aulas somando ≥ 3 h, na GPU e com a rede desligada, aguarda o terminal do usuário.

**Pendências dos milestones anteriores (terminal do usuário):**
- gate real do M5 e conferência do MKV num player;
- gate real do M4: calibração da voz, planilha e comparação cega;
- gate real do M3 e revisão da planilha;
- smoke de GPU e gate de 3 h do M2.

## Gate do M6 (spec §13)

| Item do gate | Estado | Evidência |
|---|---|---|
| Prioridade e ordem do curso | PASS | `test_queue_order.py`, `test_scheduler.py`, `test_seq_is_assigned_in_insert_order_within_one_flush`, `test_jobs_priority_command` |
| Import de pasta → jobs do curso inteiro | PASS | `test_courses.py` (ordem natural, rerun idempotente, falha isolada), `test_jobs_create_course` |
| Pause/resume/cancel/retry no curso | PASS (fake) | `test_cancel_one_job_others_finish`, `first_lesson_only` (pause/resume), `test_disk_low_mid_course_then_resume` (retry) |
| Kill durante ASR, TTS e commit sem refazer trabalho | PASS (fake) | `test_kills_in_asr_tts_and_commit` (≥ 4 tentativas `interrupted`, nenhuma task refeita), `test_faults.py` |
| Disco insuficiente injetado | PASS (fake) | `test_disk_low_mid_course_then_resume`, `test_low_disk_fails_one_task_and_suspends_queue` |
| Quota e GC | PASS | `test_quota_*`, `test_gc.py`, `test_cli_gc.py`, `test_quota_mid_course_then_gc` |
| OOM injetado | PASS (fake) | `test_oom_in_one_job_others_finish`, `test_oom_discards_runtime` |
| Recuperação e integridade por amostragem | PASS | `test_recovery_samples_finished_jobs_and_requeues_corrupt`, `test_recovery_sample_zero_hashes_nothing`, `test_recovery_respects_max_bytes` |
| Sem jobs presos ou artefatos inválidos (QA estrutural) | PASS | `test_courses.py::test_detects_each_problem`, `test_cli_courses.py`; toda a bateria termina com `courses status` limpo e `gc --verify` limpo |
| Origem alterada recusada mesmo com cache | PASS | `test_changed_source_is_refused_even_on_a_cache_hit`, `test_changed_source_fails_only_that_job` |
| Offline | PASS (fake) | `test_guard_blocks_core_and_runtime_interpreters`, `test_full_course_runs_with_network_blocked` |
| Curso real ≥ 3 h na GPU, offline, com kills | NOT_RUN | ensaio com `fake` em `docs/benchmarks/M6.md` |

## Verificação (2026-12-03)

| Comando | Resultado |
|---|---|
| `uv run pytest -m "ffmpeg or not ffmpeg"` | **incompleto:** a execução completa foi interrompida pelo Claude Code por falta de memória do sistema (≈ 13 %, sem falhas até ali). Rodar no terminal do usuário. Os testes de cada task passaram isoladamente (ledger) |
| `uv run pytest tests/unit tests/integration` (após a revisão final) | 752 passed, 1 skipped (symlink sem privilégio), 6 deselected (`ffmpeg`), exit 0 |
| suíte completa anterior (após a Task 1) | 710 passed, 3 failed, 5 skipped; as 3 falhas foram corrigidas (2 testes do scheduler sem `seq`, teardown intermitente de `test_lock`) |
| `uv run ruff check` / `ruff format --check` / `pyright` | exit 0 / exit 0 / 0 errors |

## Decisões

- ADR `docs/adr/0008-m6-batch-resilience.md`, com as emendas da implementação.
- Runbook `docs/runbooks/m6-lote.md`.
- Evidência do gate: `docs/benchmarks/M6.md`.
- Bug corrigido: a checagem de origem alterada era pulada num cache hit do `extract_audio` (commit `2da7629`).
- Revisão final (autorrevisão): a amostragem da recuperação e o `gc --verify --apply` podiam ressuscitar jobs `failed`/`cancelled`; corrigido (commit `2974ddf`).

## Próxima tarefa

1. Usuário: rodar `scripts\m6\gate_run.ps1` num curso real (≥ 3 h, rede desligada) e colar o relatório em `docs/benchmarks/M6.md`.
2. Usuário (pendente): gates reais do M5, M4, M3 e M2.
3. Revisão e merge do branch `m6-lote-resiliencia`.
4. M7 — UI local. Só começa com a aprovação do usuário.

## Histórico

- **M0 — viabilidade:** gate PASS em 2026-11-30 (`docs/benchmarks/M0.md`). Decisão: construir o BABELITH e usar o pyVideoTrans só como referência.
- **M1 — fundação:** gate PASS e merge em 2026-12-01 (PR #1).
- **M2 — transcrição robusta:** aprovado pelo usuário em 2026-12-01 e mergeado (PR #2) com os itens automatizados em PASS. O gate de 3 h na GPU e o smoke de GPU ficaram `NOT_RUN` (`docs/benchmarks/M2.md`).
- **M3 — tradução contextual:** mergeado (PR #3) em 2026-12-01 com os itens automatizados em PASS. O gate real na GPU ficou `NOT_RUN` (`docs/benchmarks/M3.md`).
- **M4 — dublagem PT-BR:** mergeado (PR #4) em 2026-12-02 com os itens automatizados em PASS. O gate real na GPU ficou `NOT_RUN` (`docs/benchmarks/M4.md`).
- **M5 — sincronização e export:** mergeado (PR #5) em 2026-12-03 com os itens automatizados em PASS. O gate real na GPU ficou `NOT_RUN` (`docs/benchmarks/M5.md`).
