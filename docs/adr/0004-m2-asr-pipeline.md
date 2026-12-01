# ADR 0004 — Pipeline de transcrição do M2

- **Status:** aceita (2026-12-01)
- **Contexto:** a spec §5.2 e o gate do M2 (§13) pedem quatro coisas:
  - chunks com checkpoint;
  - VAD;
  - proteção contra alucinação;
  - um único load de modelo ASR por estágio.

  O M0 escolheu o perfil (c): faster-whisper large-v3 `int8_float16`, VAD, `condition_on_previous_text=false`, não batched, beam 5. Na aula de 3 h esse perfil não teve laços, mas consumiu 10,2 GB de RAM, porque processava o arquivo inteiro de uma vez.

## Decisões

1. **DAG dinâmico.** O `plan_tasks` cria só três tasks: `extract_audio`, `plan_chunks` e `merge_transcript` (mais `detect_language` quando a origem é `auto`). O commit de `plan_chunks` cria uma task `asr` por chunk, na mesma transação, e a liga ao merge. Um cache hit de `plan_chunks` também cria essas tasks. Rodar a expansão duas vezes não muda nada (é idempotente). Se o plano encontrado tiver outro `plan_hash`, isso é tratado como corrupção (`INVALID_OUTPUT`).
2. **Fronteiras dos chunks pelo `silencedetect` do FFmpeg** (`noise=-35dB:d=0.3`):
   - roda na CPU e não usa modelo;
   - o alvo é 300 s;
   - a fronteira cai no centro do silêncio mais longo que fique a até ±15 s do alvo;
   - sem silêncio, a fronteira fica no próprio alvo, com sobreposição de 2 s;
   - o último chunk tem pelo menos 60 s.

   O VAD de fala (Silero) roda dentro do runtime ASR.
3. **Leitura por janela.** O WAV de 16 kHz da aula inteira continua sendo um artefato só. O runtime lê apenas a janela `read` de cada chunk (`wave.setpos`). A RAM fica limitada ao tamanho de um chunk, o que corrige os 10,2 GB do M0. Os tempos dos segmentos são absolutos no WAV.
4. **Detecção de idioma.** A task `detect_language` só existe com origem `auto`. Ela usa 5 amostras de 30 s em regiões com fala, espalhadas pela aula. O idioma escolhido é o de maior soma de probabilidades. Se esse idioma tiver menos de 70 % da soma ou vencer em menos de 3 das 5 amostras, o resultado é incerto e gera a issue `LANGUAGE_UNCERTAIN`.
5. **Política de alucinação:**
   - **Retry:** o fallback de temperatura nativo do faster-whisper, com `temperature=[0, 0.2, …, 1.0]`, `compression_ratio_threshold=2.4`, `log_prob_threshold=-1.0` e `no_speech_threshold=0.6`. É a forma de "re-tentar o segmento" (spec §5.2).
   - **`TEXT_IN_SILENCE`:** o segmento sai do texto normalizado e do SRT, continua no texto bruto e gera a issue `ASR_SUSPECT_HALLUCINATION`. A sobreposição com fala é calculada a partir do VAD do runtime.
   - **`REPEAT`, `COMPRESSION` e `PHANTOM` em região com fala:** o texto fica, recebe a flag e gera a issue `ASR_SUSPECT_HALLUCINATION` com severidade `warning`. Nunca descartamos em silêncio uma fala que o VAD detectou.
   - **`LOW_CONFIDENCE_NO_SPEECH`:** vira só flag e entra nas métricas.
6. **Revisão base da transcrição.** É o artefato JSON imutável `transcript`; o SRT original é derivado dele. As tabelas `SourceSegment` e `UnitEdit` (overlay de edições) ficam para o M3, quando houver edição.
7. **Tabelas novas: `Chunk` e `ReviewIssue`.** Quando todas as tasks terminam, o estado final do job depende das issues abertas:
   - `blocker` aberta → `needs_review`;
   - `warning` aberta → `completed_with_warnings`;
   - nenhuma das duas → `completed`.
8. **Lote do worker:**
   - a chave do lote é `(engine_id, load_key)`, onde `load_key` é o hash de `{model, compute_type, device}`;
   - jobs com modelos diferentes nunca compartilham um runtime;
   - as tasks rodam por prioridade, depois na ordem de criação do job, depois pela `unit_key` (os chunks saem em ordem);
   - quando o tempo de ocupação estoura, o worker só troca de runtime se outra chave tiver task `ready`.

   Assim o modelo carrega uma vez por estágio.
9. **Adiamentos:**
   - OOM com redução de beam: no M2, OOM descarrega o runtime e entra no retry, como no M1;
   - Qwen3-ASR e ForcedAligner;
   - `word_timestamps`: desligados no perfil (c); a granularidade é `segment`;
   - tabela `Export`;
   - VTT.
10. **`babelith export <job> --format srt`** grava em `exports/<curso>/<mídia>/<locale>/r<revisão>/`. Nunca escreve ao lado do original e nunca sobrescreve: se o arquivo já existir, usa os sufixos `-2`, `-3`.

## Consequências

- Reiniciar o worker retoma no primeiro chunk não concluído. Os chunks `succeeded` não reexecutam.
- O número de tasks de um job só é conhecido depois de `plan_chunks`. O `progress_total` é atualizado na expansão.
- Os thresholds são defaults a medir no gate de 3 h, não valores validados.
