# ADR 0003 — Escopo do scheduler e do worker no M1

- **Status:** aceita (2026-11-30)
- **Contexto:** a spec §8 descreve o scheduler completo. O M1 entrega o mínimo testável com engine fake.

## Decisões

1. **Pipeline do M1:** `extract_audio` (FFmpeg real) → `asr` (engine do perfil), uma unidade `full` por job, igual para os modos `subtitles`, `audio` e `full`. Chunks, VAD e os demais estágios entram a partir do M2.
2. **Tasks CPU sequenciais:** rodam uma a uma, sem paralelismo com a GPU. `cpu_task_concurrency` existe nas settings, mas só passa a valer no M6.
3. **Fingerprint pré-execução:** calculado no início da task a partir dos hashes dos artefatos das dependências (ou do SHA-256 da mídia, na extração), dos parâmetros do estágio no snapshot do perfil e dos metadados da engine. No ASR também entra o locale de origem. Com isso o cache hit é decidido antes de carregar a engine.
4. **Runtime carregado sob demanda:** a engine só sobe na primeira task que não for cache hit. O payload de `load` vem do perfil do primeiro job do lote.
5. **`min_free_disk_mb: 2048`** (setting nova): disco abaixo do mínimo no início da task gera `DISK_FULL` sem retry numa única task, e o job dela vai para `failed` com mensagem acionável. Depois disso o worker **suspende a fila** enquanto o espaço não volta (spec §5.1, §8.3). Com `--until-idle` ele sai; os demais jobs continuam `queued`, intactos.
6. **Job Object atribuído logo após o `Popen`:** é seguro porque o bootstrap do runtime não cria filhos antes do `load`. Os netos herdam o job (Windows 8+). Testado com neto que ignora sinais e com o pai morto por `TerminateProcess`.
7. **Recuperação:** verifica os hashes dos outputs só de jobs não terminais. A verificação por amostragem de jobs concluídos fica para o GC (M6).
8. **Temporários de tentativas que falharam:** ficam para diagnóstico. Os de sucesso, cancelamento e interrupção (removidos na recuperação) são apagados. A limpeza por idade é do GC (M6).
10. **Transações `BEGIN IMMEDIATE`:** toda transação toma o lock de escrita no início, então ler-e-escrever no worker e na CLI nunca se intercala (sem lost update). Para isso as transações são curtas: a importação faz commit a cada item e calcula probe/hash fora da transação. O worker espera o banco ocupado (`database is locked`) em vez de cair.
11. **OOM descarrega o runtime** (spec §8.2), assim como `TIMEOUT`, `UNKNOWN`, `INVALID_OUTPUT` e `CANCELLED`. A próxima task usa um processo novo.
9. **Watchdog de heartbeat:** armado só depois do `ready`. Durante o load vale apenas o `engine_stall_timeout_seconds`.

## Consequências

- O M1 prova durabilidade, idempotência e supervisão sem GPU.
- RTF e paralelismo reais só serão medidos quando as engines reais entrarem (M2+).
