# STATUS

**Data:** 2026-11-30
**Milestone:** M1 — fundação (branch `m1-fundacao`)
**Gate do M1:** todos os itens técnicos PASS. A revisão final do branch foi feita e as correções importantes estão aplicadas. Aguarda a aprovação do usuário.

## Gate do M1 (spec §13)

| Item do gate | Estado | Evidência |
|---|---|---|
| Fixture Unicode importada | PASS | `tests/integration/test_importing.py`, `tests/e2e/test_m1_cli_e2e.py`: `aula 1 — 明暗交界线 ação.mp4` em workspace `workspace 明暗 ação`, importado, processado e `completed` |
| CLI funciona | PASS | e2e via `uv run babelith ...`: `import`, `jobs create/status`, `worker run`, com exit codes 0/3/4/5 conferidos |
| DB migrável | PASS | `tests/integration/test_db.py`: upgrade, downgrade até base e upgrade de novo; o ORM bate com a migração (`compare_metadata == []`); FK, WAL e `busy_timeout` ativos |
| Contratos e testes de idempotência/paths | PASS | idempotência: `test_jobs.py`, `test_task_lifecycle.py`, `test_artifacts.py`. Paths: `test_workspace.py` (traversal, absoluto, junction), `test_importing.py` (junction ignorada). Contratos: `test_engine_contracts.py`, `test_protocol.py` |
| Instalação do core sem pesos | PASS | clone limpo + `uv sync` + `babelith doctor` com exit 0; nenhuma das libs torch, transformers, ctranslate2, faster-whisper, bitsandbytes ou onnxruntime instalada; `.venv` com 157 MB; `test_core_deps.py` |
| Supervisor com runtime fake persistente (JSONL, Job Object, watchdog) | PASS | `test_supervisor.py` (11): poluição de stdout, travado → `TIMEOUT`, congelado → morto por heartbeat, crash, canal corrompido → `INVALID_OUTPUT`, erro tipado, cancelamento mata neto, liberação de VRAM. `test_proc.py::test_parent_death_kills_tree_via_job_object` **rodou** no Windows |
| Lock de worker único testado no Windows | PASS | `test_lock.py` (segunda instância recusada, lock liberado na morte do dono); e2e com exit 4 e "já está em execução" |

**Kill/restart:**
- `test_worker.py::test_kill_worker_mid_asr_then_resume`: o worker é morto no meio do ASR. A extração não reexecuta, a task de ASR fica `interrupted` e depois `succeeded`, e o runtime órfão morre.
- `test_task_lifecycle.py`: crash entre o rename e o commit não duplica outputs.

## Verificação (2026-11-30)

| Comando | Resultado |
|---|---|
| `uv run pytest -m "ffmpeg or not ffmpeg"` (2 rodadas) | exit 0, **283 passed, 1 skipped** |
| `uv run ruff check` | exit 0 |
| `uv run ruff format --check` | exit 0 |
| `uv run pyright` | exit 0, 0 errors |

O teste pulado é `test_safe_join_refuses_symlink_component`: a conta Windows não tem privilégio para criar symlink. O mesmo caminho é coberto por `test_safe_join_refuses_windows_junction`, que rodou.

## Decisões

- ADRs: `docs/adr/0001-m1-layout.md`, `0002-cli-exit-codes.md`, `0003-m1-scheduler-scope.md`.
- Runbook: `docs/runbooks/m1-worker.md`.
- No M1, o pipeline vai até extração de áudio real e ASR fake. O perfil `balanced` falha com `MODEL_NOT_INSTALLED` (exit 3) até as engines reais entrarem no M2.

## Próxima tarefa

1. Decisão do usuário sobre o merge do branch `m1-fundacao`.
2. M2 — transcrição robusta (spec §13): runtime persistente do faster-whisper (perfil (c) do M0), chunks/VAD, checkpoints e aula ≥ 3 h com interrupção. Começa só com a aprovação do usuário.

## Histórico

- **M0 — viabilidade:** gate PASS em 2026-11-30 (`docs/benchmarks/M0.md`). Decisão: construir o BABELITH e usar o pyVideoTrans só como referência.
