# STATUS

**Data:** 2026-12-01
**Milestone:** M2 — transcrição robusta (branch `m2-transcricao`)
**Gate do M2:**
- os itens verificáveis por teste automatizado estão em PASS;
- o item "aula ≥ 3 h com dois kills" está `NOT_RUN` e aguarda a execução de `scripts/m2/gate_run.ps1` no terminal do usuário (GPU);
- o smoke de GPU (`scripts/m2/smoke_fw.py`) também ainda não rodou.

## Gate do M2 (spec §13)

| Item do gate | Estado | Evidência |
|---|---|---|
| Aula ≥ 3 h, interrupção em dois pontos, restart sem repetir chunks válidos | NOT_RUN (real) / PASS (fake) | `tests/e2e/test_m2_cli_e2e.py::test_kill_worker_twice_mid_asr_no_chunk_repeated`: CLI real, dois kills, chunks concluídos com 1 tentativa, gate avaliado (todos os checks em PASS); ensaio do `gate_run.ps1` com perfil fake em `docs/benchmarks/M2.md` |
| Fronteiras, silêncio e offsets verificados | PASS (automatizado) | `test_chunking.py` (cobertura sem lacunas, snap em silêncio, overlap forçado), `test_silence.py`, `test_merge.py` (dedup por core, conflito, nada perdido), `test_worker_chunks.py` (chunk silencioso vazio e válido, `test_srt_shifted_by_timeline_offset` com áudio atrasado 1 s) |
| Modelo ASR carregado uma vez por estágio | PASS (fake) | `test_worker_chunks.py`: um load para detect + todos os chunks; ocupação estourada não recarrega; modelos diferentes carregam separados |
| Zero laços não sinalizados; nenhum texto em silêncio sem issue | PASS (fake) | `test_transcript.py`, `test_worker_chunks.py` (laço vira issue e fica no texto; texto em silêncio sai do SRT com issue); checks do `gate_report` |
| Métricas registradas | NOT_RUN | `scripts/m2/gate_report.py` (RTF por chunk p50/p95, load_s, VRAM, issues, fronteiras) |
| Runtime persistente real | PASS (CPU tiny) | `tests/integration/test_fw_runtime.py`: duas janelas num só load, tempos absolutos, VAD, silêncio vazio, detecção de idioma |

## Verificação (2026-12-01)

| Comando | Resultado |
|---|---|
| `uv run pytest -m "ffmpeg or not ffmpeg"` | exit 0, **411 passed, 1 skipped** (symlink sem privilégio; o caminho de junction é coberto) |
| `uv run ruff check` / `ruff format --check` / `pyright` | exit 0 / exit 0 / 0 errors |

## Decisões

- ADR `docs/adr/0004-m2-asr-pipeline.md`.
- Runbook `docs/runbooks/m2-asr.md`.

## Próxima tarefa

1. Usuário: rodar o smoke de GPU e o gate de 3 h (`docs/runbooks/m2-asr.md`) e colar o relatório em `docs/benchmarks/M2.md`.
2. Revisão e merge do branch `m2-transcricao`.
3. M3 — tradução contextual. Só começa com a aprovação do usuário.

## Histórico

- **M0 — viabilidade:** gate PASS em 2026-11-30 (`docs/benchmarks/M0.md`). Decisão: construir o BABELITH e usar o pyVideoTrans só como referência.
- **M1 — fundação:** gate PASS e merge em 2026-12-01 (PR #1).
