# STATUS

**Data:** 2026-11-30
**Milestone:** M0 — viabilidade (branch `m0-viabilidade`)
**Gate do M0:** PASS (2026-11-30).

| Item do gate | Estado | Evidência |
|---|---|---|
| Dois idiomas em amostras reais | PASS | e2e `m0-20261130T142626-71588a` (en) e `m0-20261130T145804-9cfb0a` (zh) |
| Output reproduzível | PASS | e2e offline e online com saídas idênticas byte a byte (incl. WAV do TTS) |
| Benchmark | PASS | `docs/benchmarks/M0.md`, `M0-records.md`, `m0_runs.jsonl` (60 registros) |
| Offline | PASS | e2e `m0-20261130T202835-566957` com rede desligada, exit 0 |
| Decisão continuar/reutilizar | PASS | usuário: construir o BABELITH, pyVideoTrans como referência |

Verificação: pytest 164 passed / 0 skipped; ruff check, ruff format --check e pyright, todos com exit 0.

## Próxima tarefa

1. M1 — fundação (SPEC §13): escrever o plano do M1 e começar a implementação.
2. Opcional, em paralelo: transcrever as referências de ASR e preencher as planilhas de revisão de
   tradução e adaptação.
