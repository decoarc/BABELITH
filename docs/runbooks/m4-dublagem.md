# Runbook — dublagem PT-BR (M4)

Nos modos `audio` e `full`, o pipeline do job é o do M3 seguido de:

1. `plan_utterances`: uma fala por sentença traduzida, ancorada no início da voz (VAD, ±300 ms). Cada fala tem uma janela até a próxima e um orçamento de 95 % dessa janela.
2. `adapt`: uma task por lote de 40 falas, com o LLM local (llama.cpp).
   - Uma fala que cabe no orçamento passa direto (`passthrough`) e não chama o LLM.
   - As que não cabem são encurtadas, preservando números, negações e termos do glossário.
3. `tts`: uma task por lote. Cada take é medido no core, e takes vazios, com clipping ou com mais de 50 % de silêncio são refeitos (no máximo 2 retries). Os takes ficam num cache endereçado pelo conteúdo.
4. `fit` e `mix` (M5): o encaixe de cada take e a faixa dublada `dub_track.flac` com o `dub_report.json`. Veja `docs/runbooks/m5-export.md`.

Jobs criados antes do M5 mantêm `build_dub_preview`, a prévia em WAV 48 kHz, e o export dela. Para os detalhes, veja a ADR `docs/adr/0006-m4-dubbing.md`.

## Pré-requisitos

- Os pesos já provisionados em `<workspace>\models`. Nada é baixado automaticamente; sem pesos, `jobs create` falha com `MODEL_NOT_INSTALLED` (exit 3).
  - **OmniVoice** (TTS padrão dos perfis `balanced` e `fast`).
  - **GGUF do Qwen3.5** (`gguf\qwen3.5-9b-q4km` no `balanced`, `qwen3.5-4b-q8` no `fast`) e o `llama-server` em `<workspace>\bin\llama.cpp\b12847\`.
  - Os pesos do ASR e do Hy-MT2, como no M2 e no M3.
- Os runtimes isolados: `uv sync --project runtimes/omnivoice` (e `runtimes/qwen3_tts`, se for usar).
- **Licença:** os pesos do OmniVoice são CC-BY-NC, só para uso pessoal. Não publique nem venda dublagens feitas com eles.

## Voz de referência

A voz do professor nunca é extraída da aula. A referência é sempre uma gravação autorizada: a sua voz ou uma sintética.

1. **Grave 15–30 s** lendo `config\voices\reading_ptbr.txt`:
   - num cômodo silencioso, sem música nem eco;
   - com o microfone a um palmo da boca;
   - em ritmo natural de aula;
   - salve em WAV ou FLAC.
2. **Adicione a voz:**

   ```powershell
   uv run babelith voices add minha-voz --audio "C:\gravacoes\ref.wav" `
       --text "<transcrição exata da gravação>" --consent "minha própria voz"
   ```

3. **Calibre o ritmo**, que usa a GPU e por isso roda no seu terminal:

   ```powershell
   uv run babelith voices calibrate minha-voz --engine omnivoice
   ```

   O comando sintetiza as 20 frases de `config\voices\calibration_ptbr.txt` e grava a média de sílabas/s em `voice.yaml`.

   Sem calibração, o planejamento usa 5,5 sílabas/s e o job recebe a issue `VOICE_NOT_CALIBRATED` (info).

## Fluxo

```powershell
uv run babelith import "D:\Cursos\Pintura\aula 01.mp4" --json
uv run babelith jobs create --media <media_id> --source zh-CN --target pt-BR --mode audio `
    --profile balanced --voice minha-voz
uv run babelith worker run --until-idle          # GPU: rode no seu terminal
uv run babelith jobs issues <job_id>             # o que revisar
uv run babelith dub show <job_id>                # status, orçamento, estimado e medido por fala
uv run babelith dub show <job_id> --unit sen_00012   # inclui a tradução e o texto dublado
uv run babelith dub edit <job_id> sen_00012 --text "Texto novo, mais curto."
uv run babelith worker run --until-idle          # sintetiza só a fala editada
uv run babelith dub edit <job_id> sen_00012 --reset  # volta ao texto automático
uv run babelith export <job_id>                  # legendas + faixa dublada (M5: MKV no modo full)
```

- **`--no-adaptation`:** desliga o LLM. Todas as falas ficam com a tradução fiel (`disabled`) e podem passar da janela.
- **Edição:** uma fala editada (`manual`) nunca é sobrescrita pelo reprocessamento.
  - O lote `adapt` e o lote `tts` dela voltam para a fila, junto com o `fit` e o `mix`.
  - As outras falas do lote saem do cache, sem LLM nem TTS.
  - Não dá para editar com o job em execução (exit 5).
- **Interromper a qualquer momento:** o próximo `worker run` retoma do lote interrompido. Takes já no cache nunca são sintetizados de novo.
- **VRAM:** o LLM e o TTS nunca ficam carregados juntos. Todos os lotes `tts` esperam todos os lotes `adapt`.

## Issues da dublagem

| Código | Severidade | Significado | O que fazer |
|---|---|---|---|
| `VOICE_NOT_CALIBRATED` | info | ritmo provisório de 5,5 síl/s | `voices calibrate` |
| `ADAPTATION_FAILED` | warning | o LLM não produziu uma versão válida; vale a tradução fiel | `dub edit` com um texto mais curto |
| `ADAPTATION_CHECK` | warning | a adaptação cortou muito (razão de sílabas < 0,6) | conferir o sentido com `dub show --unit` |
| `DUB_OVER_WINDOW` | blocker (M5, unidade `fit:<fala>`) | o take passa da janela mesmo após o encaixe e o reencaixe | `dub edit` ou `jobs accept`; veja `m5-export.md` |
| `TTS_FAILED` | blocker | o take continuou vazio, com clipping ou em silêncio após os retries | `dub edit` ou trocar a voz; o job fica em `needs_review` |

Logs e eventos só levam códigos e contagens. O texto da aula aparece apenas no `dub show`, no banco local e nas planilhas de revisão.

## Gate do M4 (no seu terminal)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\m4\gate_run.ps1 `
    -Media <aula EN ~10 min> -Media2 <aula ZH ~10 min> -Voice minha-voz
```

O runner, para cada amostra:

1. importa, cria o job `audio` e roda o worker;
2. exporta;
3. edita uma fala e roda de novo;
4. gera `logs\m4-gate-<job>.md` (checks PASS/FAIL e métricas) e a planilha `review\<job>-dublagem.csv`.

Preencha as colunas `sentido ok` e `regras ok`.

**Comparação cega de vozes** (as mesmas 10 falas no OmniVoice e no Qwen3-TTS):

```powershell
uv run python scripts\m4\compare_tts.py <job_id> --voice minha-voz
```

Ouça os WAVs de `review\tts-compare-<job>\audio\`, preencha o `sheet.csv` e só então abra `_key\key.csv`.

**Testes de GPU** (só com a variável definida):

```powershell
$env:BABELITH_GPU_TESTS = "1"
uv run pytest tests/integration/test_llama_runtime.py tests/integration/test_tts_runtime.py -m gpu -v
```
