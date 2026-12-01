# STATUS

**Data:** 2026-12-01
**Milestone:** M3 — tradução contextual (branch `m3-traducao`)
**Gate do M3:**
- os itens verificáveis por teste automatizado estão em PASS (engines fake);
- o gate real (aulas EN e ZH com o Hy-MT2 na GPU) está `NOT_RUN` e aguarda `scripts/m3/gate_run.ps1` no terminal do usuário;
- a revisão humana de números e termos (planilha) também está `NOT_RUN`;
- o smoke de GPU (`scripts/m3/smoke_mt.py`) e o teste `tests/integration/test_hy_runtime.py` (só com `BABELITH_GPU_TESTS=1`) ainda não rodaram.

## Gate do M3 (spec §13)

| Item do gate | Estado | Evidência |
|---|---|---|
| Sentenças sem perda nem duplicação | PASS (automatizado) | `test_sentences.py::test_invariant_concat_equals_input` (200 sementes, EN e ZH), check `no_loss_in_sentences` |
| Tradução por lotes com checkpoint e um load por estágio | PASS (fake) | `test_worker_translate.py` (um load de `fake_mt`; kill no meio da tradução sem refazer lote), `test_m3_cli_e2e.py::test_kill_mid_translation_no_batch_repeated` (dois kills pela CLI) |
| Saída que não é tradução nunca vira texto silencioso | PASS (fake) | `test_translate_validate.py` (vazio, alfabeto errado, cópia da origem, repetição, explicação → retry); `test_worker_translate.py` (retry sem issue; falha persistente → `TRANSLATION_MISSING` blocker, job `needs_review`, unidade fora do SRT de destino) |
| Números e glossário verificados | PASS (automatizado) / NOT_RUN (humano) | aviso `TRANSLATION_CHECK`, check `no_unflagged_number_or_glossary_violation`; a revisão humana usa `scripts/m3/review_sheet.py` |
| Cues legíveis dentro das janelas | PASS (automatizado) | `test_cues.py` (unidade longa em várias cues, extensão sem sobrepor, CJK sem partir grafema, palavra longa inteira), `test_target_srt_cues_within_unit_windows` |
| Troca de destino reaproveita o ASR | PASS (fake) | `test_change_target_reuses_asr_and_sentences`, `test_new_target_job_does_not_rerun_asr` |
| SRT/VTT exportados como sidecars | PASS (fake) | `test_subtitle_mode_end_to_end_en_and_zh` (4 arquivos, UTF-8, LF, nunca sobrescreve) |
| Idioma ou glossário inválido recusado na criação | PASS | `test_jobs.py`, `test_cli_jobs.py::test_create_with_unsupported_language_exit2` (exit 2) |
| Runtime real Hy-MT2 | NOT_RUN | `hy_engine.py` importa no venv do runtime (transformers 5.24.1, CUDA disponível); load e geração ainda não foram executados |

## Verificação (2026-12-01)

| Comando | Resultado |
|---|---|
| `uv run pytest -m "ffmpeg or not ffmpeg"` | exit 0, **484 passed, 2 skipped**: symlink sem privilégio; `test_hy_runtime.py` sem `BABELITH_GPU_TESTS=1` |
| `uv run ruff check` / `ruff format --check` / `pyright` | exit 0 / exit 0 / 0 errors |

## Decisões

- ADR `docs/adr/0005-m3-translation.md`.
- Runbook `docs/runbooks/m3-legendas.md`.
- Evidência do gate: `docs/benchmarks/M3.md`.

## Próxima tarefa

1. Usuário: rodar `scripts\m3\gate_run.ps1` com uma aula EN e uma ZH, preencher a planilha de revisão e colar o relatório e o resumo em `docs/benchmarks/M3.md`.
2. Usuário (pendente do M2): smoke de GPU e gate de 3 h do M2 (`docs/runbooks/m2-asr.md`).
3. Revisão e merge do branch `m3-traducao`.
4. M4 — dublagem. Só começa com a aprovação do usuário.

## Histórico

- **M0 — viabilidade:** gate PASS em 2026-11-30 (`docs/benchmarks/M0.md`). Decisão: construir o BABELITH e usar o pyVideoTrans só como referência.
- **M1 — fundação:** gate PASS e merge em 2026-12-01 (PR #1).
- **M2 — transcrição robusta:** aprovado pelo usuário em 2026-12-01 e mergeado (PR #2) com os itens automatizados em PASS. O gate de 3 h na GPU e o smoke de GPU ficaram `NOT_RUN` (`docs/benchmarks/M2.md`).
