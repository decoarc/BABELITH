# Runbook — transcrição (M2)

O pipeline de cada job é:

1. `extract_audio`;
2. `plan_chunks`;
3. `detect_language` (só com `--source auto`);
4. `asr` (uma task por chunk de ~5 min);
5. `merge_transcript`.

Para os detalhes, veja a ADR `docs/adr/0004-m2-asr-pipeline.md`.

## Pré-requisitos

- Os pesos já provisionados em `<workspace>\models\<dir>` (`large-v3`, `large-v3-turbo` ou `faster-whisper-tiny`). Nada é baixado automaticamente. Sem pesos, `jobs create` falha com `MODEL_NOT_INSTALLED` (exit 3).
- O runtime isolado instalado: `uv sync --project runtimes/faster_whisper` (uma vez).

## Fluxo

```powershell
uv run babelith import "D:\Cursos\Pintura\aula 01.mp4" --json            # anota o media_id
uv run babelith jobs create --media <media_id> --source zh-CN --target pt-BR --mode subtitles --profile balanced
uv run babelith worker run --until-idle                                   # GPU: rode no seu terminal
uv run babelith jobs status <job_id>                                      # chunks, issues e o SRT
uv run babelith jobs issues <job_id>                                      # o que revisar
uv run babelith export <job_id> --format srt                              # cópia em <workspace>\exports\...
```

- **Perfis:**
  - `balanced`: large-v3, perfil (c) do M0;
  - `fast`: large-v3-turbo, cerca de 2,5× mais rápido;
  - `fake`: testes, sem GPU.
- **Origem:** informe `--source` sempre que souber o idioma. Com `auto`, o idioma é detectado em 5 amostras com fala. Uma detecção incerta abre a issue `LANGUAGE_UNCERTAIN`.
- **Interromper a qualquer momento** (Ctrl+C, fechar o terminal, queda de energia): o próximo `worker run` retoma no primeiro chunk não concluído. Chunks concluídos nunca são refeitos.
- **Export:** desde o M3, o `export` grava as legendas original e traduzida em SRT/VTT (`docs/runbooks/m3-legendas.md`). O SRT só da transcrição continua em `jobs status` (`outputs.srt_source`).

## Issues de revisão

| Código | Significa | O que fazer |
|---|---|---|
| `ASR_SUSPECT_HALLUCINATION` (texto em silêncio) | o Whisper produziu texto onde o VAD não detectou fala; o trecho **saiu do SRT** e ficou só na transcrição bruta | Ouça o trecho (horário na issue). Se houver fala real, reporte. |
| `ASR_SUSPECT_HALLUCINATION` (REPEAT/COMPRESSION/PHANTOM) | laço de repetição, texto muito compressível ou frase-fantasma conhecida; o texto **ficou** no SRT | Confira o trecho; laços longos costumam ser lixo. |
| `ASR_BOUNDARY_CONFLICT` | dois chunks leram a mesma região de forma diferente; as duas leituras ficaram | Confira o trecho na fronteira. |
| `LANGUAGE_UNCERTAIN` | a detecção automática ficou abaixo de 70 % ou o idioma variou | Recrie o job com `--source` explícito. |

Um job com issue `warning` aberta termina `completed_with_warnings`, e o SRT é gerado mesmo assim.

## Gate do M2 (aula ≥ 3 h, dois kills)

No seu terminal:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\m2\gate_run.ps1 -Media "C:\DEV\BABELITH\vids\01..第一课线稿以及线稿的重要性_1.mp4" -Source zh-CN
```

O script:

1. importa a aula e cria o job;
2. mata a árvore do worker com 25 % e com 60 % dos chunks concluídos;
3. reinicia o worker;
4. no fim, roda `scripts\m2\gate_report.py`.

Acompanhe pelo próprio terminal ou pelo log `<workspace>\logs\m2-gate-<data>.log`. O relatório fica em `<workspace>\logs\m2-gate-<job>.md` (e `.json`), sem texto da aula, e o exit code é 0 só com todos os checks em PASS.

Para um smoke rápido de GPU (120 s):

```powershell
uv run python scripts\m2\smoke_fw.py --model large-v3 --seconds 120
```

## Problemas comuns

| Sintoma | Causa | O que fazer |
|---|---|---|
| `MODEL_NOT_INSTALLED`, exit 3, no `jobs create` | pesos ausentes em `<workspace>\models\<dir>` | Provisione o modelo. O BABELITH não baixa nada sozinho. |
| task `asr` com `OOM` | VRAM insuficiente | O runtime é descartado e a task é retentada num processo novo. Se persistir, use `--profile fast` ou feche outros programas que usam a GPU. |
| task `asr` com `TIMEOUT` | runtime sem progresso por `engine_stall_timeout_seconds` (300 s) | Veja `<workspace>\logs\runtimes\faster_whisper-*.log`. |
| `ENGINE_INCOMPATIBLE` no load | CUDA/cuDNN do runtime incompatível | `uv run babelith doctor --runtimes`. |

`BABELITH_PROFILES_DIR` aponta para outra pasta de perfis. É usado em desenvolvimento e testes.
