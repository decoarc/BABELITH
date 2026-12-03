# ADR 0007 — M5: encaixe, mixagem e export MKV

- **Status:** aceita (2026-12-02). Desenho aprovado pelo usuário com o reencaixe automático (opção A).
- **Contexto:** a spec §5.5 (política de fit), §5.6 (timeline, mixagem e exportação), §5.7 e o gate do M5 (§13, AC-02, AC-05, AC-07) pedem:
  - cada take dentro da janela, sem acelerar ilimitadamente, apagar fala ou sobrepor em silêncio;
  - uma faixa dublada contínua e normalizada;
  - um MKV com vídeo copiado, áudio original, dublagem e legendas, mais um manifesto com SHA-256.

  O M4 (ADR 0006) entrega takes por utterance e uma prévia que só posiciona os takes. O M0 já tem `export/mux.py` (MKV), `export/verify.py` (hash dos pacotes de vídeo) e `timeline/placement.py` (timeline em blocos).

## Decisões

1. **Pipeline dos modos `audio` e `full`.**

   ```
   … plan_utterances → adapt × N → tts × N → fit → mix
   ```

   - **`fit`** (CPU, uma task por job) depende de `plan_utterances`, de todos os `adapt` e de todos os `tts`.
     - É uma task só porque o lugar de cada fala depende de onde a anterior terminou, inclusive entre lotes: o silêncio entre duas falas é a sobra da anterior e a antecipação da seguinte.
     - O custo fica baixo porque cada take encaixado vai para um cache, e uma nova execução só processa o que mudou.
   - **`mix`** (CPU) depende de `plan_utterances` e do `fit`, e substitui `build_dub_preview` nos jobs novos.
   - Jobs do M4 já criados mantêm `build_dub_preview`: o executor continua registrado.
2. **Encaixe (`fit`)**, por take `ok`, em ordem de tempo, na ordem da política da §5.5:
   1. **Antecipar.** Se o take passa do fim da janela, o início recua no máximo até `max(window_start_ms, fim real da fala anterior)`. A antecipação já está incluída no `budget_ms` do M4. O início nunca atrasa.
      - Uma fala que estourou a janela não empurra a seguinte: para a seguinte, a anterior termina no máximo em `window_end_ms`. A sobreposição fica visível como `over_window`.
   2. **Acelerar.** Se ainda não cabe, aplica `atempo` do FFmpeg (sem mudar o pitch) com a razão mínima necessária, até `max_tempo` (1,15). A duração é medida depois do ajuste. O take nunca é desacelerado: `min_tempo` (0,90) só é validado como faixa de configuração.
   3. **Normalizar.** Cada take recebe um ganho rumo a um RMS alvo intermediário (−20 dBFS, configurável), com teto de pico. O cálculo é no core (numpy), sem dependência nova.
   4. **Saída.** O take encaixado é WAV mono 48 kHz num cache endereçado pelo conteúdo, `<ws>/cache/fit/`, com a chave do take, a razão, o ganho e a versão do algoritmo.
   5. **Documento.** O `FitDoc` do job traz, por utterance:
      - `status`: `ok | over_window | failed | missing`;
      - `placed_start_ms`, `tempo`, `shift_ms`, `gain_db`;
      - `overflow_ms`: o que sobra depois da antecipação e de `max_tempo`;
      - `squeeze`: estimado ÷ alvo, quando o TTS recebeu `target_ms`.
3. **Reencaixe automático** (passo 5 da §5.5):
   - **Quando dispara.** Quando o `fit` termina, o hook do core junta os itens `over_window` que não são `manual` e cuja rodada é menor que `max_fit_regenerations` (2).
   - **Novo orçamento.** Para cada um, grava em `fit_budget` (tabela nova) `budget_ms = floor(budget_atual × janela ÷ duração_natural)` e sobe a rodada em 1.
     - janela = `window_end_ms − window_start_ms`;
     - duração natural = a do take antes do `atempo`.
   - **Reprocessamento.** Os lotes `adapt` e `tts` afetados, o `fit` e o `mix` voltam para pending de uma vez. Assim o worker carrega o LLM uma vez e o TTS uma vez por rodada.
   - **Parâmetro `_fit`.** O orçamento reduzido chega ao `adapt`, ao `tts` (`target_ms`) e ao `fit` pelo parâmetro de lote `_fit`, como o `_edits` do M4. Ele entra na fingerprint e é retirado do pedido ao runtime. As outras falas saem do cache.
   - **Rodadas esgotadas, ou fala `manual`:** `DUB_OVER_WINDOW` passa a **blocker**, sobre a unidade `fit:<id>`. Enquanto aberto, o job fica em `needs_review`.
   - **Issues de janela.** O `tts` deixa de emitir `DUB_OVER_WINDOW`; o `fit` passa a ser a fonte dessa issue.
   - **Fala comprimida.** Quando `squeeze > max_tempo`, o take recebe `DUB_FAST_SPEECH` (warning). Não há reencaixe: o texto já não coube no orçamento.
   - **Edição.** `dub edit` apaga o `fit_budget` daquela fala. Uma fala `manual` só passa pelos passos 1 a 3.
4. **Mixagem (`mix`).**
   - **Timeline.** `render_timeline` em blocos, 48 kHz, com cada take em `placed_start_ms`. A duração é a do áudio de origem e há silêncio nas lacunas. Uma sobreposição só existe se um blocker foi aceito; nesse caso os takes são somados e a sobreposição é contada.
   - **Loudness.** `loudnorm` em duas passagens no FFmpeg (medir, depois aplicar com `linear=true`), alvo −16 LUFS e true peak ≤ −1 dBTP. A saída é `dub_track.flac` estéreo 48 kHz.
   - **Relatório.** O `dub_report.json` ganha:
     - o loudness medido e final;
     - as contagens de `tempo`, `shift`, `over_window`, `fast_speech` e `overlaps`;
     - os percentis de tempo.
   - **Duração.** A faixa tem a mesma duração da origem em amostras. Isso é verificado.
5. **Exceções.**
   - `babelith jobs accept <job> <issue_id> --reason "…"` marca um blocker ou warning como `accepted` e grava a justificativa, que fica só no banco.
   - O status do job é recalculado.
   - Exceções aceitas aparecem no manifesto e no `jobs issues`.
6. **Export.**
   - **Bloqueio.** `babelith export` recusa (exit 4) um job de dublagem com blocker aberto.
   - **Modo `full`:** um MKV `<mídia>.<alvo>.mkv` em `exports/…/r<rev>/`. Contém:
     - o vídeo `0:v:0` em stream copy;
     - o áudio original selecionado, em cópia, `title=Original`, com o idioma de origem;
     - a dublagem (FLAC padrão, AAC por perfil), `title=Dublado PT-BR`, `language=por`, `default`;
     - as legendas SRT de origem e PT-BR, com idioma ISO 639-2 e nenhuma `default`;
     - os capítulos (`-map_chapters 0`).
   - **Offset.** A dublagem recebe `-itsoffset` igual ao offset da timeline do áudio original, para começar no mesmo PTS.
   - **Streams descartados.** Outros streams de vídeo, áudio, legenda ou anexo são descartados e listados no manifesto e num aviso da CLI. Vídeo nunca é recodificado: se a cópia falhar, o erro é acionável (exit 4).
   - **Fonte sem vídeo:** MKV só com áudio e legendas, com aviso.
   - **Modo `audio`:** `dub_track.flac` como sidecar, mais as legendas.
   - **Os dois modos** exportam SRT e VTT como sidecars e um `<mídia>.<alvo>.manifest.json`, com:
     - os arquivos e seus SHA-256;
     - o SHA-256 da mídia de origem;
     - os streams mapeados e os descartados;
     - job, revisão, perfil e engines;
     - as exceções aceitas;
     - o resultado das verificações.
   - **Escrita.** Arquivo temporário no mesmo diretório, depois `ffprobe`, verificações e `os.replace`. Nunca `-y`; versões anteriores preservadas.
   - **Verificações do MKV**, com erro e o temporário apagado se falharem:
     - as faixas e os idiomas esperados;
     - o hash dos pacotes de vídeo igual ao da origem (`video_packet_hash`);
     - a duração da faixa dublada dentro de 100 ms da faixa original;
     - o hash da origem inalterado.
7. **Perfis.**
   - `params.fit`: `max_tempo`, `min_tempo`, `max_fit_regenerations`, `rms_target_dbfs`, `units_per_task` (igual ao das utterances).
   - `params.mix`: `loudness_lufs`, `true_peak_dbtp`, `sample_rate`, `channels`.
   - `params.export`: `audio_codec` (`flac | aac`).
8. **Fora do M5:**
   - `voiceover_ducked` e `separated_background`, que a spec marca como opcionais;
   - MP4;
   - QA de outliers de pitch e energia;
   - retranscrição da dublagem (M8).

## Emendas (revisão final do M5, 2026-12-02)

- **§3, novo orçamento.** `budget_ms = floor(min(budget_atual, estimado) × janela ÷ duração_natural)`. Com o orçamento atual como base, uma voz mais lenta que o ritmo estimado estourava a janela com uma estimativa ainda dentro do orçamento: a adaptação passava o texto direto e a rodada era perdida. Partindo da estimativa, o novo orçamento fica sempre abaixo dela e o LLM encurta o texto. O `FitItem` passa a guardar `estimated_ms`.
- **§2, passo 4.** O take `ok` encaixado é cortado para o slot planejado, em amostras. Takes de 24 kHz e a saída do `atempo` raramente têm um número inteiro de ms. Sem o corte, um take antecipado ou acelerado até o fim da janela invadia o seguinte em algumas amostras e criava uma sobreposição que nenhuma issue explicava. `FIT_ALGO_VERSION` = 2.
- **§5, exceções do encaixe.** Uma exceção aceita em `fit:<fala>` é identificada pela unidade e pelo código, não pela posição. Ela continua aceita enquanto a fala tiver a issue, mesmo que a posição mude, e é apagada quando a fala passa a caber. Assim nunca fica obsoleta no manifesto.
