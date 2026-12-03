# STATUS

**Data:** 2026-12-02
**Milestone:** M5 — sincronização e export (branch `m5-mix-mkv`)

**Gate do M5:**
- os itens verificáveis por teste automatizado estão em PASS (engines fake);
- o ensaio do gate com o perfil `fake` passou 7/7 checks nas amostras EN e ZH (`docs/benchmarks/M5.md`);
- o gate real está `NOT_RUN`: aulas EN e ZH no modo `full`, na GPU, aguardam `scripts/m5/gate_run.ps1` no terminal do usuário, mais a conferência das faixas num player.

**Pendências dos milestones anteriores (terminal do usuário):**
- gate real do M4: calibração da voz, planilha e comparação cega;
- gate real do M3 e revisão da planilha;
- smoke de GPU e gate de 3 h do M2.

## Gate do M5 (spec §13)

| Item do gate | Estado | Evidência |
|---|---|---|
| Áudio original + dublado e legendas selecionáveis | PASS (fake) | `test_mux_end_to_end`, `test_full_export_produces_verified_mkv`, check `mkv_streams` |
| Vídeo em stream copy comprovado | PASS (fake) | `test_video_hash_preserved`, manifesto `checks.video_copy`, check `video_copy` |
| Duração e offset na tolerância | PASS (fake) | `test_dub_aligned_with_delayed_audio` (±20 ms), verificação do MKV (±100 ms), `test_mix_track_length_and_loudness` (amostras exatas) |
| Encaixe: antecipar, acelerar até 1,15×, nunca atrasar | PASS | `test_fit_plan.py`, `test_fit_places_every_ok_take`, `test_fitted_takes_never_exceed_their_planned_slot` |
| Reencaixe automático com limite de rodadas | PASS (fake) | `test_slow_voice_refits_then_fits`, `test_refit_stops_after_max_rounds`, `test_manual_unit_never_refits` |
| Sem sobreposição não aprovada | PASS (fake) | blocker `DUB_OVER_WINDOW`, `jobs accept`, `test_accepted_fit_exception_follows_the_unit`, check `no_unapproved_overlap` |
| Loudness −16 LUFS, TP ≤ −1 dBTP; faixa muda sem loudnorm | PASS (fake) | `test_mix_track_length_and_loudness`, `test_silent_track_skips_loudnorm` |
| Export nunca sobrescreve; falha não deixa arquivos | PASS | `test_second_export_never_overwrites_and_failure_leaves_nothing`, `test_mux_failure_leaves_no_partial` |
| Originais intactos; origem alterada recusada | PASS | `test_changed_source_refused`, manifesto `source.sha256` |
| Kill no meio do TTS: fit e mix rodam uma vez | PASS (fake) | `test_kill_mid_tts_then_fit_and_mix_once` (CLI) |
| Gate real EN/ZH na GPU e conferência no player | NOT_RUN | ensaio com `fake` em `docs/benchmarks/M5.md` |

## Verificação (2026-12-02)

| Comando | Resultado |
|---|---|
| `uv run pytest -m "ffmpeg or not ffmpeg"` | exit 0, **703 passed, 6 skipped**: 4 testes de GPU sem `BABELITH_GPU_TESTS=1`, 1 amostra local ausente e 1 de symlink sem privilégio |
| `uv run ruff check` / `ruff format --check` / `pyright` | exit 0 / exit 0 / 0 errors |

## Decisões

- ADR `docs/adr/0007-m5-fit-mix-export.md`, com as emendas da revisão final.
- Runbook `docs/runbooks/m5-export.md`.
- Evidência do gate: `docs/benchmarks/M5.md`.

## Próxima tarefa

1. Usuário: rodar `scripts\m5\gate_run.ps1` (EN + ZH, modo `full`) e conferir o MKV num player.
2. Usuário (pendente): gates reais do M4, M3 e M2.
3. Revisão e merge do branch `m5-mix-mkv`.
4. M6 — só começa com a aprovação do usuário.

## Histórico

- **M0 — viabilidade:** gate PASS em 2026-11-30 (`docs/benchmarks/M0.md`). Decisão: construir o BABELITH e usar o pyVideoTrans só como referência.
- **M1 — fundação:** gate PASS e merge em 2026-12-01 (PR #1).
- **M2 — transcrição robusta:** aprovado pelo usuário em 2026-12-01 e mergeado (PR #2) com os itens automatizados em PASS. O gate de 3 h na GPU e o smoke de GPU ficaram `NOT_RUN` (`docs/benchmarks/M2.md`).
- **M3 — tradução contextual:** mergeado (PR #3) em 2026-12-01 com os itens automatizados em PASS. O gate real na GPU ficou `NOT_RUN` (`docs/benchmarks/M3.md`).
- **M4 — dublagem PT-BR:** mergeado (PR #4) em 2026-12-02 com os itens automatizados em PASS. O gate real na GPU ficou `NOT_RUN` (`docs/benchmarks/M4.md`).
