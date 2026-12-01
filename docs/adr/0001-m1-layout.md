# ADR 0001 — Layout do código no M1

- **Status:** aceita (2026-11-30)
- **Contexto:** a spec §4.1 propõe `apps/{api,cli,worker}` e `src/babelith/{domain,application,infrastructure,pipeline,engines}` e permite ajustar o layout no M1. O M0 deixou módulos puros e testados no nível superior do pacote: `media`, `asr`, `text`, `export`, `timeline`, `subtitles`, `quality`, `adaptation` e `bench`.

## Decisão

- **Módulos do M0:** continuam onde estão. São funções de domínio sem dependências de infraestrutura.
- **Camadas novas:**
  - `domain/`: estados, erros, locale e ids;
  - `infrastructure/`: workspace, db, artefatos, lock, processos e logs;
  - `engines/`: contratos, protocolo JSONL, registry e supervisor;
  - `application/`: contexto, importação, jobs, tasks, stages e worker.
- **Sem pasta `apps/`:** a CLI é o pacote `babelith/cli/`; o worker roda por `babelith worker run`, e a API (M7) entrará como `babelith/api/`.
- **Migrações:** as migrações Alembic ficam dentro do pacote (`infrastructure/db/migrations`), sem `alembic.ini`. O `Config` é montado em código, e `upgrade()` funciona fora do repositório.
- **Dependências entre camadas:** `application` não importa `cli`. `AppContext` vive em `application/context.py`, e a CLI o reexporta.

## Consequências

- Nenhuma mudança nos imports usados pelos scripts do M0.
- Os módulos novos seguem a separação da spec sem mover código validado.
- Revisitar se o pacote raiz ficar difícil de navegar. A alternativa é mover os módulos do M0 para `domain/` numa refatoração mecânica.
