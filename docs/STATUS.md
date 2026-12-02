# STATUS

**Data:** 2026-12-02
**Milestone:** M4 — dublagem PT-BR (branch `m4-dublagem`)

**Gate do M4:**
- os itens verificáveis por teste automatizado estão em PASS (engines fake);
- o gate real está `NOT_RUN`: aulas EN e ZH com o LLM e o OmniVoice na GPU aguardam `scripts/m4/gate_run.ps1` no terminal do usuário;
- a calibração da voz, a revisão humana (planilha) e a comparação cega de vozes também estão `NOT_RUN`;
- os testes de runtime real (`test_llama_runtime.py`, `test_tts_runtime.py`, só com `BABELITH_GPU_TESTS=1`) ainda não rodaram.

**Pendências dos milestones anteriores (terminal do usuário):**
- gate real do M3 e revisão da planilha;
- smoke de GPU e gate de 3 h do M2.

## Gate do M4 (spec §13)

| Item do gate | Estado | Evidência |
|---|---|---|
| Falas no tempo de origem, com orçamento pela janela | PASS (automatizado) | `test_utterances.py`, `test_vad.py`, `test_plan_expands_adapt_and_tts` |
| Adaptação só quando não cabe, preservando as regras | PASS (fake) | `test_adapt_validate.py`, `test_all_passthrough_never_calls_the_llm`, `test_over_budget_units_are_adapted`, `test_retry_then_ok_and_persistent_failure` (`ADAPTATION_FAILED`) |
| Edição manual nunca sobrescrita; editar sintetiza só a fala | PASS (fake) | `test_manual_edit_is_kept`, `test_edit_one_utterance_synthesizes_one`, `test_audio_mode_preview_export_and_edit` (CLI) |
| TTS por fala com cache, medição no core e retry | PASS (fake) | `test_tts_cache.py`, `test_tts_retry_then_ok`, `test_tts_persistent_failure_is_a_blocker`, `test_tts_cache_reused_by_a_second_job` |
| Kill no meio do TTS não refaz takes | PASS (fake) | `test_kill_mid_tts_reuses_cache` (CLI) |
| OOM no TTS falha a task sem corromper o job | PASS (fake) | `test_tts_oom_fails_the_task_cleanly` |
| Prévia 48 kHz com a duração da origem + `dub_report.json` | PASS (fake) | `test_preview_and_report`, `test_dub_report.py`, export do `.dub-preview.wav` |
| Ritmo da voz calibrado por engine | PASS (fake) | `test_calibrate_with_fake_tts_saves_the_rate`, `test_rate_change_changes_adapt_fingerprint` |
| Nenhum texto de aula em eventos | PASS | `test_no_lesson_text_in_events` |
| Runtimes reais (llama.cpp, OmniVoice, Qwen3-TTS) | NOT_RUN | os três importam nos seus venvs; load e geração não foram executados |
| Gate real EN/ZH, revisão humana e comparação de vozes | NOT_RUN | ensaio com `fake` em `docs/benchmarks/M4.md` (4/4 checks PASS) |

## Verificação (2026-12-02)

| Comando | Resultado |
|---|---|
| `uv run pytest -m "ffmpeg or not ffmpeg"` | exit 0, **610 passed, 5 skipped**: 4 testes de GPU sem `BABELITH_GPU_TESTS=1` e 1 de symlink sem privilégio |
| `uv run ruff check` / `ruff format --check` / `pyright` | exit 0 / exit 0 / 0 errors |

## Decisões

- ADR `docs/adr/0006-m4-dubbing.md`.
- Runbook `docs/runbooks/m4-dublagem.md`.
- Evidência do gate: `docs/benchmarks/M4.md`.

## Próxima tarefa

1. Usuário: gravar a voz de referência, rodar `voices add` e `voices calibrate`.
2. Usuário: rodar `scripts\m4\gate_run.ps1` (EN + ZH), preencher a planilha e fazer a comparação cega (`scripts\m4\compare_tts.py`).
3. Usuário (pendente): gate real do M3 e gate de 3 h do M2.
4. Revisão e merge do branch `m4-dublagem`.
5. M5 — fit, mix e MKV. Só começa com a aprovação do usuário.

## Histórico

- **M0 — viabilidade:** gate PASS em 2026-11-30 (`docs/benchmarks/M0.md`). Decisão: construir o BABELITH e usar o pyVideoTrans só como referência.
- **M1 — fundação:** gate PASS e merge em 2026-12-01 (PR #1).
- **M2 — transcrição robusta:** aprovado pelo usuário em 2026-12-01 e mergeado (PR #2) com os itens automatizados em PASS. O gate de 3 h na GPU e o smoke de GPU ficaram `NOT_RUN` (`docs/benchmarks/M2.md`).
- **M3 — tradução contextual:** mergeado (PR #3) em 2026-12-01 com os itens automatizados em PASS. O gate real na GPU ficou `NOT_RUN` (`docs/benchmarks/M3.md`).
