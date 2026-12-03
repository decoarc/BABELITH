# Runbook — curso inteiro, fila e manutenção (M6)

O M6 processa um curso inteiro sem supervisão. Decisões: ADR `docs/adr/0008-m6-batch-resilience.md`.

## Curso inteiro

```powershell
uv run babelith import "D:\cursos\pintura"                       # cria o curso e importa as aulas
uv run babelith courses list                                     # id do curso
uv run babelith jobs create --course <curso> --source en --target pt-BR --mode full --profile balanced --voice <voz>
uv run babelith worker run                                       # deixe rodando
uv run babelith courses status <curso>                           # andamento por aula
```

- **Ordem das aulas.** Os jobs são criados na ordem natural dos caminhos (`02` antes de `10`, sem diferenciar maiúsculas), e o worker segue essa ordem (`job.seq`).
- **Repetir o comando.** Rodar `jobs create --course` de novo, depois de importar aulas novas, cria só os jobs que faltam.
- **Falha em uma aula.** Uma aula que não passa na validação (idioma, voz, glossário) aparece como `falhou` com o código do erro. As outras são criadas normalmente, e o comando sai com 4.
- **`--idempotency-key`** não vale com `--course`: a chave é derivada do curso, da mídia e do pedido.

## Prioridade

```powershell
uv run babelith jobs create --media <mídia> ... --priority 10     # na criação
uv run babelith jobs priority <job> 10                            # depois (-100..100; maior primeiro)
```

A prioridade vale na próxima escolha de engine. O lote em curso nunca é interrompido, e o limite de ocupação de 30 min evita que um job espere para sempre.

## Espaço em disco e quota

Em `<workspace>\config.yaml`:

```yaml
schema_version: 1
execution:
  min_free_disk_mb: 2048        # espaço livre mínimo no disco
  workspace_quota_mb: 200000    # opcional: teto para artifacts, cache, tmp e jobs
  workspace_high_water: 0.9     # aviso (evento quota_high) a partir de 90 % da quota
```

| O worker diz | Significado | O que fazer |
|---|---|---|
| `fila suspensa: pouco espaço livre em disco` | o disco ficou abaixo de `min_free_disk_mb`; um job falhou com `DISK_FULL` e os outros esperam | libere espaço, `jobs retry <job>`, `worker run` |
| `fila suspensa: quota do workspace excedida` | o uso chegou a `workspace_quota_mb`; nenhum job falha | `babelith gc --apply`, ou aumente a quota, e `worker run` |

A quota não conta `exports`, `voices`, `models`, `db` nem `logs`.

## GC (limpeza)

Pare o worker antes: o `gc` precisa do lock do worker e sai com 5 se ele estiver rodando.

```powershell
uv run babelith gc                 # só lista, por categoria (nada é removido)
uv run babelith gc --apply         # remove
uv run babelith gc --verify        # confere o hash de todos os artefatos referenciados (exit 4 se houver inválidos)
uv run babelith gc --verify --apply  # e reprocessa as tasks dos inválidos
```

Jobs `failed` e `cancelled` com artefato inválido só aparecem no relatório: nunca voltam à fila sozinhos (use `jobs retry`).

| Categoria | O que é |
|---|---|
| `orphan_artifact` | artefato que nenhuma task referencia |
| `loose_file` | arquivo em `artifacts/` sem registro (sobra de um crash entre a promoção e o commit) |
| `failed_tmp` | temporários de tentativas encerradas há mais de `failed_tmp_retention_days` (7) |
| `cache_entry` | takes de TTS ou de encaixe que nenhum documento de saída referencia |
| `staging` | sobras de escrita dos runtimes de TTS |

- Só entra no plano o que tem mais de `gc_safety_hours` (24 h).
- O `--apply` confere cada item de novo antes de remover.
- Nunca são tocados: exports, vozes, modelos, banco, logs, originais e o cache de adaptação. Se um documento de takes não puder ser lido, o cache inteiro fica.

## Recuperação ao iniciar o worker

Ao iniciar, o worker:

1. encerra runtimes órfãos;
2. devolve à fila as tasks que estavam rodando;
3. confere os hashes dos jobs em aberto;
4. confere uma amostra de `recovery_verify_sample` (2 %) dos artefatos de jobs concluídos (nunca de jobs `failed` ou `cancelled`), até `recovery_verify_max_mb` (2 GB).

Um artefato corrompido faz a task e as dependentes rodarem de novo. Um job concluído nessa situação volta para `queued`, e os exports já gerados não são tocados.

## Problemas do `courses status`

| Código | Significado |
|---|---|
| `JOB_STUCK` | job em `queued`/`running` sem nenhuma task aberta |
| `COMPLETED_WITH_UNFINISHED_TASK` | job concluído com uma task que não terminou |
| `OUTPUT_MISSING` | task concluída sem saída, ou com o arquivo ausente |
| `DUB_INCOMPLETE` | dublagem concluída sem faixa mixada, ou com falas fora do encaixe |

Com algum problema o comando sai com 4. Abra uma issue com a saída `--json` (ela não tem texto de aula).

## Paralelismo

O worker é sequencial: as tasks de CPU rodam entre os lotes de GPU. `cpu_task_concurrency` fica reservado (ADR 0008 §1) até uma medição mostrar que vale a pena.

## Gate do M6 (seu terminal)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\m6\gate_run.ps1 -CourseDir "D:\cursos\pintura" -Source en -Voice <voz>
```

Use um curso com várias aulas somando pelo menos 3 h. O script:

1. pede para desligar a rede;
2. cria os jobs do curso;
3. mata o worker no ASR e no TTS e o derruba logo depois de promover um artefato, antes do commit;
4. termina o curso;
5. gera `logs\m6-gate-<curso>.md`.

Cole o relatório em `docs/benchmarks/M6.md`.
