# ADR 0009 — M7: UI local

- **Status:** aceita (2026-12-04). O usuário aprovou o início do M7 e pediu para seguir o spec sem rodada de perguntas ("pode seguir"). As escolhas abaixo que o spec não fixa são do autor e estão marcadas como tal.
- **Contexto:** spec §10.2 (API v1), §11 (telas), §13 (gate do M7: "E2E importa mídia de teste, acompanha progresso, pausa/retoma, edita trecho, reexporta; segurança loopback e Unicode testadas; sem ações simuladas") e decisão 012 (web local FastAPI + React/TS + SSE). O M7 é o **MVP de produto**: usar o BABELITH sem terminal.

  Já existe do M1–M6, e a UI reaproveita sem duplicar regra de negócio:
  - a camada `babelith.application` (`create_job`, `create_course_jobs`, `pause/resume/cancel/retry_job`, `set_job_priority`, `job_status`, `list_jobs`, `course_status`, `import_media`/`discover`, `list_issues`/`accept_issue`, `export_job_result`, `plan_gc`/`apply_gc`), que a CLI já usa;
  - eventos persistidos em `job_event` (id inteiro autoincremental, payload já redigido);
  - o worker como processo único por workspace (`WorkerLock`), com recuperação provada pela bateria do M6;
  - Job Objects para matar árvores de processos (`infrastructure/proc.py`).

## Intenção

O usuário dá dois cliques num atalho, uma aba do navegador abre, e ele importa um curso, cria os jobs, acompanha a fila e exporta, sem abrir terminal. A UI nunca mente sobre o estado: tudo que mostra vem do banco e do worker de verdade.

**Não objetivos:** distribuição como instalador ou `.exe` (Tauri fica para depois de validar a distribuição, decisão 012); acesso remoto ou multiusuário; novas engines; mudar o pipeline.

**Anti-objetivos:** progresso fictício ou ETA sem amostra; ação na UI que não chama o núcleo de verdade; API acessível por outra máquina ou por página maliciosa no mesmo PC; navegador lendo caminho arbitrário do disco; texto de aula em log.

## Decisões

1. **Pré-requisito dispensado.** O spec §11 diz que o M7 começa depois do benchmark do vídeo longo. Os gates reais na GPU (M2–M6) continuam `NOT_RUN`, e o usuário decidiu seguir assim em 2026-12-04. Consequência: gargalos reais de desempenho podem aparecer depois da UI pronta. Nada no M7 depende de número de desempenho.

2. **O M7 é dividido em dois (escolha do autor).** Cada parte tem branch, plano e PR próprios.
   - **M7a — base e operação:** servidor e segurança, controle do worker, eventos ao vivo, atalho de abertura, telas **Dashboard**, **Biblioteca** (com import), **Novo job** e **Fila** (com detalhe do job, issues, aceite de exceção e export).
   - **M7b — revisão e acabamento:** **Editor** (transcrição, tradução, falas, edição com controle de revisão, preview de áudio com Range), **Configurações**, **Exportações**, GC pela UI, ETA rotulada, estimativa de disco no Novo job.
   - O gate do spec (§13) fecha no M7b. O M7a tem gate próprio (decisão 14).

3. **Stack.**
   - Backend: **FastAPI + uvicorn** no core (não são dependências de IA). Pydantic para os contratos da API.
   - Frontend em `web/`: **React + TypeScript + Vite + Tailwind**, **pnpm** com lockfile, **Vitest** para unidades e **Playwright** para e2e. O Playwright usa o **Chrome já instalado** (`channel: "chrome"`), sem baixar navegador.
   - O build do frontend gera `web/dist/`, servido pelo próprio FastAPI em `/`. `web/dist/` e `node_modules/` ficam fora do Git.
   - Tipos TypeScript gerados do OpenAPI (`openapi-typescript`). O schema é exportado por script e um teste falha se o arquivo versionado estiver desatualizado.

4. **Um processo, um comando: `babelith ui`.**
   - Sobe o servidor em `127.0.0.1` na porta `ui.port` (padrão 8765; se ocupada, a primeira livre acima, até +20) e abre o navegador já autenticado (decisão 6).
   - Instância única por workspace: grava `<ws>/ui/server.json` (pid, porta, horário). Um segundo `babelith ui` que encontra o servidor vivo só abre o navegador nele (pedindo um código novo, decisão 6) e sai com 0.
   - Sem `web/dist/`, sai com 3 e a mensagem do comando de build.
   - Fechar a janela do console encerra servidor e worker filho.
   - `babelith ui --no-browser` só imprime a URL (testes e uso avançado).

5. **Worker controlado pela UI.**
   - O servidor inicia o worker como **processo filho** (`python -m babelith worker run`), dentro de um Job Object com kill-on-close: se o servidor morrer, o worker morre junto, e a recuperação do M6 cuida do resto.
   - `ui.autostart_worker: true` por padrão: o worker sobe com a UI.
   - **Parada graciosa:** a API cria `<ws>/worker.stop`; o worker confere esse arquivo entre tasks (nunca no meio de uma) e sai com 0, apagando-o. Se não sair em `ui.worker_stop_timeout_s` (padrão 120), o servidor mata a árvore. Matar é seguro (gate de resiliência do M6), só refaz a task em curso.
   - **Worker externo:** se o lock já estiver com outro processo (por exemplo, `worker run` aberto no terminal), a UI mostra "worker externo (pid N)" e não oferece iniciar nem parar.
   - O estado do worker exposto é real: `stopped | starting | running | stopping | external`, mais `suspended_reason` quando a fila estiver suspensa por disco ou quota (lido do log estruturado ou de um arquivo de estado escrito pelo worker; o builder escolhe, desde que reflita o worker de verdade).

6. **Segurança local (spec §10.2).**
   - Bind só em `127.0.0.1`. Nada em `0.0.0.0`.
   - **Host allowlist:** só `127.0.0.1:<porta>` e `localhost:<porta>`; qualquer outro `Host` recebe 400. Isso fecha o DNS rebinding.
   - **Sessão por cookie:** ao subir, o servidor gera um segredo de sessão aleatório (32 bytes, só em memória). O navegador recebe um cookie `babelith_session` `HttpOnly; SameSite=Strict; Path=/`.
   - **Como o navegador ganha o cookie sem segredo durável na URL:** o processo que abre o navegador (o próprio `babelith ui`, ou um segundo `babelith ui`) lê a chave de lançamento em `<ws>/ui/server.json`, pede ao servidor um **código de uso único** (`POST /auth/code`, chave num header, válido por 60 s) e abre `http://127.0.0.1:<porta>/auth/bootstrap?code=<código>`. O servidor troca o código pelo cookie e redireciona para `/` sem o código. O código usado ou vencido não vale de novo.
   - Toda rota de `/api/v1` exige o cookie, inclusive GET e SSE (o conteúdo é sensível). Sem cookie: 401 e a UI mostra "abra pelo atalho do BABELITH".
   - **Mutação** (POST, PATCH, DELETE) exige também `Origin` igual à origem do servidor e o header `X-Babelith: 1`. Sem CORS: nenhum middleware CORS, nenhum wildcard.
   - `docs_url`, `redoc_url` e `openapi_url` desligados no servidor; o schema só sai pelo script.
   - Caminhos: nenhuma rota recebe caminho de arquivo para **servir** conteúdo; arquivos são servidos por ID. Caminhos só entram no navegador de pastas do import, limitados às raízes autorizadas (decisão 9), com o mesmo filtro de links e reparse points do `discover`.

7. **API v1 do M7a** (subconjunto do §10.2; o resto entra no M7b).

   | Método | Rota | Finalidade |
   |---|---|---|
   | GET | `/health` | sem autenticação, só `{"ok": true}` e a versão |
   | GET | `/api/v1/system/doctor` | relatório do doctor (cacheado por 5 min, `?refresh=1` força) |
   | GET | `/api/v1/system/summary` | contagens do dashboard: jobs por estado, horas importadas, uso do workspace e quota, issues abertas |
   | GET/POST | `/api/v1/worker`, `/worker/start`, `/worker/stop` | estado e controle do worker |
   | GET | `/api/v1/profiles`, `/voices`, `/glossaries` | catálogos para o Novo job, com engines ausentes marcadas |
   | GET | `/api/v1/courses`, `/courses/{id}` | biblioteca e relatório do curso (`course_status`) |
   | GET/POST/DELETE | `/api/v1/import-roots` | raízes autorizadas para importação |
   | GET | `/api/v1/import-roots/{i}/browse?rel=` | pastas e mídias dentro de uma raiz |
   | POST | `/api/v1/imports/preview`, `/imports/commit` | descoberta (síncrona) e importação (202 + operação) |
   | GET | `/api/v1/media`, `/media/{id}` | metadados e streams |
   | POST/GET | `/api/v1/jobs` | criar (mídia ou curso; `Idempotency-Key`) e listar (paginado) |
   | GET | `/api/v1/jobs/{id}` | estado, etapas, tasks, progresso |
   | POST | `/api/v1/jobs/{id}/pause`, `/resume`, `/cancel`, `/retry`, `/priority` | ações da fila |
   | GET | `/api/v1/jobs/{id}/issues` | issues paginadas |
   | POST | `/api/v1/jobs/{id}/issues/{issue_id}/accept` | aceite com motivo |
   | POST | `/api/v1/jobs/{id}/exports` | export (202 + operação) |
   | GET | `/api/v1/operations/{id}` | estado de import ou export em andamento |
   | GET | `/api/v1/events` | SSE (decisão 8) |

   - Erros sempre `{code, message, details, request_id}`. Mapeamento: `INVALID_INPUT` e similares → 400; recurso ausente → 404; `JobConflict` e estado incompatível → 409; schema → 422; engine ou modelo indisponível → 503.
   - Listagens com `limit` (padrão 50, máx 200) e `cursor` opaco.
   - **Operações** (import e export) rodam em thread do servidor, uma por vez por tipo, registradas em memória com id, estado, itens feitos/total e erro. Perdem-se se o servidor reiniciar, o que é aceitável porque import e export já são idempotentes e não deixam grupo parcial (M5).

8. **Eventos ao vivo (SSE).**
   - `GET /api/v1/events` lê `job_event` com `id > cursor` a cada 1 s e envia cada linha com `id:` igual ao id do banco. Filtro opcional `?job=<id>`.
   - Reconexão com `Last-Event-ID`: replay de até 1000 eventos; se o cursor for mais antigo, envia `event: reset` e o cliente recarrega o estado por snapshot.
   - Estado do worker e das operações vai em eventos sem `id` (`worker`, `operation`), que são snapshots completos: perder um não importa.
   - O cliente nunca confia só no SSE: ao (re)conectar, refaz os GETs da tela.

9. **Raízes de importação.** O navegador não escolhe caminho livre (spec §10.2).
   - Settings nova `ui.import_roots: list[str]` em `<ws>/config.yaml`.
   - Adicionar uma raiz é uma mutação autenticada onde o usuário digita o caminho absoluto da pasta: é a concessão explícita dele. A raiz precisa existir, ser pasta, não ser link ou reparse point, e não pode ser o workspace nem estar dentro dele.
   - O navegador de pastas lista só dentro de uma raiz, por caminho relativo; `..`, caminho absoluto, link e reparse point são recusados (testado).

10. **Leitura sem disputar o lock do worker.** O engine atual abre toda transação com `BEGIN IMMEDIATE`, o que faria cada GET da UI disputar a escrita com o worker. A API usa um **segundo engine só de leitura** (transação adiada, `PRAGMA query_only=ON`) para os GETs e o SSE. Mutações usam o engine normal, com o mesmo tratamento de "database is locked" do worker.

11. **Progresso honesto (spec §11).**
   - Por etapa: tasks concluídas / total da etapa (para o ASR, chunks; para TTS e fit, falas).
   - Global do job: tasks concluídas / total de tasks, rotulado "tarefas", **sem ponderação** no M7a. O método fica escrito na própria tela (tooltip) e no runbook.
   - Sem ETA no M7a. Total desconhecido (job ainda expandindo etapas) aparece como indeterminado.

12. **Atalho de abertura (Windows).**
   - `babelith ui --install-shortcut` cria um atalho **BABELITH** na Área de Trabalho e no Menu Iniciar, que roda `uv run --project <repo> babelith ui` numa janela de console minimizada.
   - Criado por PowerShell com lista de argumentos (`WScript.Shell`), sem montar string de shell com caminho do usuário.
   - O console minimizado é a "janela do app": fechar encerra tudo. O atalho é documentado como de uso pessoal; empacotar de verdade fica para depois (decisão 012).

13. **UI.**
   - Strings em PT-BR num módulo único (`web/src/i18n/pt-BR.ts`), preparado para outro idioma sem catálogo grande.
   - Acessibilidade: navegação por teclado, labels, foco visível, estado nunca só por cor (ícone ou texto junto), escala do Windows.
   - Unicode: nomes de pasta e de curso com acentos, CJK e emoji aparecem e roundtripam (testado).
   - Direção visual: ferramenta de desktop sóbria e densa, legível por horas; o builder define com a skill de design.

14. **Gate do M7a.**
   - Testes de API (pytest + `TestClient`) para cada rota, incluindo segurança: Host errado, Origin errado, sem cookie, código reutilizado ou vencido, sem `X-Babelith`, path traversal e reparse point no navegador de pastas, nomes Unicode.
   - Teste do controle do worker com processo real e perfil `fake`: start, stop gracioso entre tasks, stop forçado após timeout, worker externo detectado.
   - **E2E Playwright** (Chrome do sistema, perfil `fake`, workspace temporário): abrir pelo bootstrap, adicionar raiz, importar uma pasta de teste com nome Unicode, criar jobs do curso, acompanhar o progresso ao vivo, pausar e retomar, ver uma issue, exportar e ver o resultado. Sem nada simulado na UI.
   - `ruff`, `pyright`, `pnpm typecheck`, `pnpm lint`, `pnpm test` limpos.

## Consequências

- Duas dependências novas no core (`fastapi`, `uvicorn`), uma settings nova (`ui`), um comando novo (`babelith ui`) e uma mudança pequena no worker (arquivo de parada entre tasks).
- O repositório passa a ter um projeto Node em `web/`. Rodar a UI exige `pnpm install` e `pnpm build` uma vez; o runbook e o `README` explicam.
- O M7b herda a base de segurança, eventos e operações sem retrabalho.

## Deixado para o plano/builder

- Formato exato dos JSONs da API, desde que gerados por modelos Pydantic e exportados no OpenAPI.
- Como o estado de suspensão do worker chega à API (decisão 5).
- Bibliotecas de roteamento e de dados no React (por exemplo, React Router e TanStack Query), escolhidas pelo builder e registradas no plano.
- Layout e identidade visual das telas.
