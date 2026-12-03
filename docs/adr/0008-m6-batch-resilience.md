# ADR 0008 — M6: lote e resiliência

- **Status:** aceita (2026-12-03). Desenho aprovado pelo usuário com o worker sequencial (opção A).
- **Contexto:** a spec §8, §15 e o gate do M6 (§13, AC-01, AC-03, AC-06, AC-07, AC-09) pedem que o BABELITH processe **um curso inteiro** sem supervisão: vários vídeos, ≥3 h de ponta a ponta, sobrevivendo a kill no meio do ASR, do TTS e do commit, a disco insuficiente e a OOM, sem jobs presos nem artefatos inválidos, e offline de verdade. O M6 fecha o MVP técnico por CLI.

  Já existe do M1–M5:
  - `jobs pause/resume/cancel/retry/accept/issues`;
  - `import` de pasta recursivo, que cria o `course`;
  - `task.priority`, ordenação priority desc → job FIFO, limite de ocupação por engine (`stage_max_occupancy_minutes`);
  - recuperação na inicialização: kill de runtimes órfãos, tasks `running` → `interrupted` → `ready`, hash dos artefatos de jobs **não terminais**;
  - `min_free_disk_mb` (`DISK_FULL` + fila suspensa), OOM descarrega o runtime;
  - logs rotativos (10 MB × 5);
  - caches por conteúdo em `<ws>/cache/{adapt,tts,fit}`.

## Intenção

O usuário aponta para a pasta de um curso, cria os jobs de todas as aulas com um comando, deixa o worker rodando dias se preciso, e no fim tem um relatório por curso dizendo o que está pronto para exportar, o que precisa de revisão e o que falhou — sem nunca perder trabalho concluído, sem lotar o disco e sem apagar nada que seja dele.

**Não objetivos:** paralelismo CPU × GPU (decisão 1), UI (M7), novas engines, mudança de qualidade de tradução/voz, job de um curso como entidade de primeira classe no scheduler.

**Anti-objetivos:** GC que apaga export, original, voz ou artefato ainda referenciado; qualquer comando destrutivo sem dry-run; recuperação que refaz trabalho íntegro; testes de resiliência que passam só porque a falha não foi realmente injetada.

## Abordagens consideradas

- **(A) Worker sequencial, escolhida pelo usuário em 2026-12-03.** Tasks CPU continuam rodando uma por vez entre os lotes GPU. `cpu_task_concurrency` segue sem efeito e fica documentado assim. Paralelismo só entra com medição real mostrando que as tasks CPU pesam no tempo total, via ADR nova.
- **(B) Pool de tasks CPU em paralelo à GPU.** Rejeitada para o M6: mexe no núcleo do scheduler, da recuperação e do commit — exatamente o que o M6 precisa provar estável — com ganho não medido (a GPU deve dominar).

## Decisões

1. **Execução sequencial.** Nada muda no laço do worker além de prioridade (decisão 3) e verificação por amostragem (decisão 6). O doctor e o runbook dizem que `cpu_task_concurrency` está reservado.

2. **Criação em lote: `babelith jobs create --course <course_id>`.**
   - Mutuamente exclusivo com `--media`. Cria um job por mídia do curso com as mesmas opções (`--target`, `--source`, `--mode`, `--profile`, `--glossary`, `--voice`, `--no-adaptation`, `--priority`).
   - Ordem: caminho canônico da mídia (ordem natural de aula: `02` antes de `10`), para o FIFO seguir a sequência do curso.
   - Idempotente sem chave do usuário: a chave de cada job é derivada de `course_id + media_id + request_hash` (`--idempotency-key` é recusado com `--course`, exit 2). Rodar de novo após importar aulas novas cria só as que faltam.
   - Uma mídia que falha na validação (idioma, glossário, voz) não aborta as outras: o relatório lista criado / existente / falhou por item; exit 4 se alguma falhou, 0 caso contrário.
   - `babelith import <pasta> --create-jobs …` **não** entra: dois passos explícitos são mais fáceis de revisar e repetir.

3. **Prioridade de job.**
   - Coluna nova `job.priority INTEGER NOT NULL DEFAULT 0` (migration).
   - `jobs create … --priority N` e `babelith jobs priority <job_id> <N>` (inteiro, −100..100; maior = mais urgente).
   - A urgência do worker passa a ser `(-job.priority, -task.priority, job.created_at, unit_key, task.created_at)`. `task.priority` continua sendo a prioridade interna do plano.
   - Mudar a prioridade não interrompe o lote em curso; vale na próxima escolha de engine (o limite de ocupação de 30 min já evita starvation).
   - `jobs list` mostra a prioridade.

4. **Quota do workspace.** Settings novas em `execution`:
   - `workspace_quota_mb: int | None = None` (sem quota por padrão);
   - `workspace_high_water: float = 0.9` (fração da quota).

   Medição: soma dos tamanhos em `artifacts/`, `cache/`, `tmp/` e `jobs/` (não conta `exports/`, `voices/`, `models/`, `db/`, `logs/`), recalculada no início de cada lote de engine e não a cada task.
   - Acima de `high_water`: evento `quota_high` e aviso no `worker` e no `courses status`, a fila segue.
   - Acima da quota: mesmo comportamento de disco baixo do ADR 0003 §5 — a task que ia começar não começa, a fila fica suspensa com mensagem acionável (`babelith gc`), sai com `--until-idle`. Diferente do `DISK_FULL`, **nenhum job vai para `failed`**: estourar a quota é estado do workspace, não erro do job.
   - `min_free_disk_mb` continua como está.

5. **GC: `babelith gc`.**
   - Dry-run por padrão: imprime o plano (o que, quanto espaço, por categoria). `--apply` executa. `--json` para o relatório.
   - Só roda com o `worker.lock` adquirido; com o worker rodando, exit 5 com mensagem.
   - Categorias, cada uma com janela de segurança `gc_safety_hours` (default 24) sobre o mtime:
     1. **Artefatos órfãos:** linha `artifact` sem nenhuma `task_output` referenciando, e o arquivo dela.
     2. **Arquivos soltos em `artifacts/`:** sem linha no banco (o órfão do crash entre rename e commit, spec §8.2).
     3. **Temporários de tentativas falhas** em `tmp/` com mais de `failed_tmp_retention_days` (default 7). Tentativas `running` nunca.
     4. **Entradas de cache** (`cache/adapt|tts|fit`) que nenhum output de task `succeeded` referencia. O builder define como enumerar as referências a partir dos documentos de output (TTS/fit/adapt); se uma referência não puder ser determinada com certeza, a entrada **fica**.
   - Nunca toca: `exports/`, `voices/`, `models/`, `db/`, `logs/`, originais, nem qualquer coisa referenciada por job em qualquer estado.
   - Remoção arquivo a arquivo, registrando no log de GC; falha de um arquivo não aborta o resto e aparece no relatório.

6. **Verificação de integridade por amostragem.**
   - Na recuperação, além dos jobs não terminais (como hoje), verifica o SHA-256 de uma amostra dos artefatos referenciados por jobs terminais: `recovery_verify_sample: float = 0.02` (fração, 0 desliga), com teto `recovery_verify_max_mb: 2048` por inicialização para não atrasar o arranque.
   - Corrupção num job terminal: invalida a task e os descendentes como hoje, emite `artifact_corrupt` e o job volta a `queued` (as tasks reprocessam do cache onde der). Export já gerado não é tocado.
   - `babelith gc --verify` verifica **todos** os artefatos e só reporta (com `--apply`, invalida como acima).

7. **Relatório por curso (QA estrutural): `babelith courses list` e `babelith courses status <course_id> [--json]`.**
   - Por mídia: job(s), estado, progresso, blockers/warnings abertos, exceções aceitas, se está pronto para exportar, último erro (código, sem texto de aula).
   - Totais do curso: duração total, prontos / em revisão / falhos / em andamento / sem job.
   - **Invariantes verificadas e listadas como problemas:**
     - job não terminal sem nenhuma task `pending|ready|running|retry_wait` (job preso);
     - job `completed*` com task obrigatória não `succeeded`;
     - task `succeeded` sem output ou com artefato ausente (sem recalcular hash; isso é o `gc --verify`);
     - job de dublagem `completed*` sem `dub_track` ou com `fit` faltando utterance.
   - Exit 0 sem problemas, 4 com problemas, 2 com curso inexistente.
   - Nada de texto de aula na saída (`redact()`).

8. **Resiliência: correções e cobertura de falhas.** O M6 começa auditando, com testes, cada cenário de §14 "Fault injection" no nível do curso (vários jobs, perfil `fake`):
   - kill do worker durante ASR, durante TTS, **entre a promoção do artefato e o commit**, e durante o commit;
   - disco insuficiente no meio do curso (min_free e quota);
   - OOM injetado em ASR e TTS;
   - mudança do arquivo de origem entre import e execução;
   - cancelamento de um job do curso com os demais seguindo;
   - duas instâncias do worker.

   Critério de cada teste: depois do restart, todos os jobs terminam (ou ficam em estado acionável explicado), nenhuma task concluída é refeita (contagem de execuções no fake), nenhum artefato referenciado inválido, `courses status` sem problemas. Bugs encontrados são corrigidos no M6, com o teste que os expôs. Pontos de injeção que faltarem no fake runtime ou no worker entram como hooks de teste (variável de ambiente lida só pelo fake/pelo harness de teste, nunca no caminho de produção sem a variável).

9. **Offline.**
   - Teste automatizado: curso completo com perfil `fake` sob um guard que faz qualquer conexão de socket não-loopback falhar (core e runtimes fake). Prova que o core não tenta rede.
   - Gate real: `scripts/m6/gate_run.ps1` instrui a desligar a rede (ou bloquear no firewall) antes de rodar e registra no relatório se a rede estava indisponível (teste de conexão a um host externo falhando) — o usuário confirma.

10. **Gate real (terminal do usuário).** `scripts/m6/gate_run.ps1` + `src/babelith/bench/m6_gate.py`:
    - curso com vários vídeos somando ≥3 h, perfil real, offline;
    - kills durante ASR, TTS e commit (o script mata o worker em momentos escolhidos por evento no log e reinicia);
    - relatório `docs/benchmarks/M6.md`: RTF por estágio e total, pico de VRAM/RAM, disco, contagem de tasks reaproveitadas, resultado do `courses status`.
    - Ensaio com o perfil `fake` roda no CI local como nos milestones anteriores.

## Consequências

- Uma migration (`job.priority`), quatro settings novas, três comandos novos (`jobs priority`, `gc`, `courses`) e `--course` no `jobs create`.
- O worker continua sequencial; o tempo de uma aula é a soma dos estágios. Se o gate real mostrar tasks CPU relevantes no total, abre-se ADR para paralelismo.
- GC conservador: pode deixar lixo quando não consegue provar que é lixo. Preferimos espaço a perder dado.

## Deixado para o plano/builder

- Formato exato das saídas de texto da CLI (PT-BR) e dos JSONs.
- Como enumerar referências de cache a partir dos outputs (decisão 5.4), respeitando a regra "na dúvida, fica".
- Mecanismo do guard de rede no teste e dos hooks de injeção, desde que inativos em produção.
- Ordem natural de nomes (decisão 2): implementação simples de chave numérica por trechos.

## Emendas da implementação (2026-12-03)

1. **`job.seq`** (migration `0005`, junto com `job.priority`). É um número monotônico, atribuído ao inserir o job. O `created_at` só tem milissegundos, então os jobs de um curso criados de uma vez podiam empatar. O FIFO do worker passa a ser `(-job.priority, -task.priority, job.seq, unit_key, task.created_at)`.
2. **`quota_high`** é emitido no job da primeira task pronta do lote (eventos são por job). A suspensão por quota aparece em `worker run --json` como `suspended_reason: "quota"`, e a de disco como `"disk"`.
3. **Origem alterada.** O hash do original agora é conferido antes do cache hit do `extract_audio`.
   - Antes, só era conferido quando o estágio rodava de fato. Um cache hit (o mesmo conteúdo já extraído por outro job) processava uma aula cujo original tinha mudado, o que viola a spec §8.3.
   - Bug encontrado pela bateria de falhas do curso.
4. **GC.**
   - As referências de cache valem pela chave (o nome do arquivo), não pelo caminho absoluto gravado nos documentos. Assim um workspace movido não faz o cache vivo parecer lixo.
   - Os diretórios temporários de qualquer tentativa que não esteja `running` são coletados após `max(failed_tmp_retention_days, gc_safety_hours)`.
5. **`courses status`.**
   - `JOB_STUCK` vale só para os estados ativos (`queued`, `running`, `pausing`, `cancelling`): `needs_review` e `paused` esperam o usuário.
   - As contagens ganharam a chave `cancelled`.
   - "Pronto para exportar" é calculado no próprio relatório (job concluído, sem blocker aberto, faixa dublada presente), sem mexer no caminho do export do M5.
6. **Pontos de crash.** São dois: `commit.after_promote` e `commit.before_db_commit`, com `@estágio` opcional e saída 86. Ficam inertes sem `BABELITH_FAULT_CRASH_AT`. O gate real usa `commit.after_promote` sem estágio, para cair no próximo commit, seja qual for o estágio.
7. **Guarda offline do teste.** Um `tests/offline/sitecustomize.py` é carregado via `PYTHONPATH` pelo core e pelos runtimes. Não houve mudança no código de produção.
8. **Jobs parados não voltam à fila.** A amostragem da recuperação só confere artefatos de jobs concluídos, e o `gc --verify --apply` não reprocessa tasks de jobs `failed` ou `cancelled`: o artefato inválido é reportado e o job fica como o usuário o deixou (`jobs retry` o retoma). Achado da revisão final.
