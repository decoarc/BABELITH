# Runbook — importar, criar job e rodar o worker (M1)

O workspace padrão é `%LOCALAPPDATA%\BABELITH`. Para usar outro, passe `--workspace PATH` ou defina `BABELITH_WORKSPACE`.

## Fluxo

```powershell
uv run babelith import "D:\Cursos\Pintura" --recursive --json   # anota os media_id
uv run babelith jobs create --media <media_id> --target pt-BR --mode subtitles --profile fake --idempotency-key aula1
uv run babelith worker run --until-idle
uv run babelith jobs status <job_id>
```

- **`--dry-run` no `import`:** mostra o que seria importado sem gravar nada.
- **Repetir `jobs create`** com a mesma `--idempotency-key` devolve o mesmo job.
- **Controle da fila:**
  - `jobs pause` deixa a task atual terminar;
  - `jobs cancel` encerra a engine e mantém os checkpoints concluídos;
  - `jobs resume` retoma só o que falta;
  - `jobs retry` reenfileira um job `failed`.

## Problemas comuns

| Sintoma | Causa | O que fazer |
|---|---|---|
| `worker já está em execução neste workspace (pid N)`, exit 4 | outro worker segura `worker.lock` | Use o worker que já está rodando ou encerre-o. O lock some sozinho se o processo morrer. |
| `MODEL_NOT_INSTALLED`, exit 3 | o perfil usa uma engine não registrada em `config/engines.yaml` (no M1, só `ffmpeg` e `fake_asr`) | Use `--profile fake`. Engines reais chegam no M2. |
| task `failed` com `DISK_FULL` | espaço livre abaixo de `execution.min_free_disk_mb` (padrão 2048) | Libere espaço e rode `jobs retry <job_id>`. |
| task `failed` com `INVALID_INPUT` "o arquivo original mudou" | a mídia foi alterada ou movida depois da importação | Reimporte o arquivo e crie um job novo. |
| `NO_AUDIO_STREAM` no import | o arquivo não tem faixa de áudio | Nada a fazer; o item é ignorado. |
| worker morto (crash, kill, desligamento) | — | Rode `worker run` de novo. Ele mata runtimes órfãos, devolve as tasks interrompidas à fila sem gastar tentativa e reverifica os artefatos dos jobs abertos. |

## Onde olhar

| O quê | Onde |
|---|---|
| Logs do núcleo (JSON por linha, sem texto de aula) | `<workspace>\logs\babelith.log*` |
| stderr de cada runtime | `<workspace>\logs\runtimes\<engine>-<sessão>-<id>.log` |
| Eventos do job | tabela `job_event` em `<workspace>\db\babelith.sqlite3`, ou `jobs status --json` |
| Temporários de tentativas que falharam (mantidos para diagnóstico) | `<workspace>\tmp\<job>\<task>\<tentativa>\` |
