# STATUS

**Data:** 2026-12-11
**Milestone:** M7a mergeado (PR #7). Próximo: M7b — Editor, Configurações, Exportações.

**Depois do M7a:** licença Apache-2.0 e README em inglês (PR #8), CI e templates (PR #9), release `v0.1.0` (2026-12-08), UI mais enxuta (PR #10), correções do scheduler, da saída UTF-8 da CLI e dos gates e2e do M5/M7a (PR #11).

**Gate do M7a:** o e2e real pela UI passou (3/3 execuções, perfil `fake`, `docs/benchmarks/M7a.md`). Faltam a verificação manual do atalho e a da escala do Windows, que ficam `NOT_RUN` até o usuário conferir.

**Pendências dos milestones anteriores (terminal do usuário):**
- gate real do M6 (curso ≥ 3 h, GPU, offline) e a suíte completa;
- gate real do M5: amostra EN passou em 2026-12-24, com a voz calibrada e o prompt `adaptation_v3` (`docs/benchmarks/M5.md`); faltam a amostra ZH, a conferência do MKV num player e ouvir os cortes fortes da adaptação;
- gate real do M4: calibração da voz, planilha e comparação cega;
- gate real do M3 e revisão da planilha;
- smoke de GPU e gate de 3 h do M2.

## M7a — o que entrou

- `babelith ui`: servidor local (FastAPI em 127.0.0.1), uma instância por workspace, worker como processo filho, atalho do Windows (ADR `docs/adr/0009-m7-local-ui.md`).
- API v1 com sessão por cookie, eventos ao vivo (SSE), operações de import e export.
- Web (`web/`, React + Vite + Tailwind): Painel, Biblioteca (pastas autorizadas, navegador, import), Novo job, Fila e detalhe do job.
- Runbook `docs/runbooks/m7-ui.md`. Direção visual em `PRODUCT.md` e `.impeccable/surfaces/`.
- Ficam para o M7b: Editor, Configurações, Exportações, GC pela UI, ETA e estimativa de disco.

## Verificação do M7a (2026-12-04)

| Comando | Resultado |
|---|---|
| `uv run pytest tests/unit tests/integration -m "ffmpeg or not ffmpeg"` | 860 passed, 5 skipped (4 de GPU, que exigem `BABELITH_GPU_TESTS=1`, e 1 symlink sem privilégio), exit 0 |
| `uv run pytest tests/e2e/test_m7a_ui_e2e.py` | 1 passed (4 execuções) |
| e2e dos M1–M6 (`tests/e2e`, fora o M7a) | **NOT_RUN nesta sessão:** a suíte completa estoura a memória do Claude Code; rodar `uv run pytest -m "ffmpeg or not ffmpeg"` no terminal do usuário |
| `uv run ruff check` / `ruff format --check` / `pyright` | exit 0 / exit 0 / 0 errors |
| `uv run python scripts/m7/export_openapi.py --check` | exit 0 |
| `pnpm --dir web typecheck` / `lint` / `test` / `build` | exit 0 / exit 0 / 31 passed / exit 0 |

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
3. Usuário: conferir o atalho e a escala do Windows (checklist em `docs/benchmarks/M7a.md`).
4. M7b (Editor, Configurações, Exportações). Só começa com a aprovação do usuário.

## Histórico

- **M0 — viabilidade:** gate PASS em 2026-11-30 (`docs/benchmarks/M0.md`). Decisão: construir o BABELITH e usar o pyVideoTrans só como referência.
- **M1 — fundação:** gate PASS e merge em 2026-12-01 (PR #1).
- **M2 — transcrição robusta:** aprovado pelo usuário em 2026-12-01 e mergeado (PR #2) com os itens automatizados em PASS. O gate de 3 h na GPU e o smoke de GPU ficaram `NOT_RUN` (`docs/benchmarks/M2.md`).
- **M3 — tradução contextual:** mergeado (PR #3) em 2026-12-01 com os itens automatizados em PASS. O gate real na GPU ficou `NOT_RUN` (`docs/benchmarks/M3.md`).
- **M4 — dublagem PT-BR:** mergeado (PR #4) em 2026-12-02 com os itens automatizados em PASS. O gate real na GPU ficou `NOT_RUN` (`docs/benchmarks/M4.md`).
- **M6 — lote e resiliência:** mergeado (PR #6) em 2026-12-04 com os itens automatizados em PASS. O gate real ficou `NOT_RUN` (`docs/benchmarks/M6.md`).
- **M5 — sincronização e export:** mergeado (PR #5) em 2026-12-03 com os itens automatizados em PASS. O gate real na GPU ficou `NOT_RUN` (`docs/benchmarks/M5.md`).
