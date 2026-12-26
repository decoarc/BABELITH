# ADR 0006 — Dublagem do M4: voz, adaptação de fala e TTS por utterance

- **Status:** aceita (2026-12-02)
- **Contexto:** a spec §5.5, §5.5.1 e o gate do M4 (§13) pedem:
  - voice profiles com ritmo calibrado;
  - adaptação de fala por um LLM local quando a tradução não cabe;
  - TTS por utterance com cache;
  - prévia para ouvir;
  - editar uma fala sem sintetizar todas.

  O M0 (§2.4, §2.5, §3) mediu duas engines de TTS:
  - **OmniVoice:** RTF 0,25 e controle de duração; pesos CC-BY-NC;
  - **Qwen3-TTS 1.7B:** RTF ≈ 3, sem controle de duração.

  Também mediu o Qwen3.5-9B Q4_K_M como LLM de adaptação.

## Decisões

1. **Pipeline dos modos `audio` e `full`.** O modo `subtitles` não muda. Os novos estágios:

   ```
   … translate × N → plan_utterances → adapt × N → tts × N → build_dub_preview
   ```

   - **`plan_utterances`** (CPU): uma utterance por `SentenceUnit` traduzida (1:1).
     - Uma unidade sem tradução (`TRANSLATION_MISSING`) não vira utterance.
     - Ele expande os lotes `adapt:batch:NNNN` e `tts:batch:NNNN` (40 unidades).
   - **Cada `tts` depende de todos os `adapt`.** Assim o LLM e o TTS nunca dividem a VRAM, e todas as adaptações rodam numa única sessão do LLM.
2. **Janela da utterance.**
   - O início é ancorado no onset de energia mais próximo, em ±300 ms (`start_source: vad|asr`). É um VAD por energia no core: o transcript não guarda o VAD do ASR.
   - A janela pode antecipar até 300 ms no silêncio livre anterior e termina no início ancorado da próxima utterance.
   - `budget_ms = floor(janela × 0,95)`.
3. **Adaptação.**
   - Estimativa por sílabas PT-BR, depois da normalização para fala.
   - **Passthrough** quando cabe, sem chamar o LLM. O runtime `llama_adapt` só sobe o `llama-server` no primeiro item que precisa dele.
   - **Prompt `adaptation_v2`**, versionado e com hash na fingerprint; temperatura 0,2 e seed 1234.
   - **Validação determinística:**
     - números e unidades iguais;
     - negações mantidas;
     - termos do glossário mantidos;
     - nenhum termo novo;
     - PT-BR não vazio;
     - estimativa ≤ orçamento × 1,05.
   - **Retries:** no máximo 2, com os motivos da falha.
   - **Falha persistente:** `dub_text = translated_text`, `ADAPTATION_FAILED` (warning).
   - **Compressão < 0,6:** `ADAPTATION_CHECK` (warning).
   - **`--no-adaptation`:** registrado no job. Nunca há provider remoto.
4. **Voz.**
   - `<ws>/voices/<id>/voice.yaml` com referência autorizada, hash e `rates` por engine.
   - O ritmo é calibrado com `voices calibrate`. Sem calibração vale 5,5 síl/s provisório, com a issue info `VOICE_NOT_CALIBRATED`.
   - A voz do professor nunca é extraída: uma referência só entra por `voices add`.
   - A voz padrão é `synth-aiden-ptbr` (sintética do M0, sotaque pt-PT) até o usuário gravar a dele.
5. **TTS.**
   - **Engine padrão:** OmniVoice nos perfis `balanced` e `fast`, pela velocidade e pelo controle de duração. A licença é CC-BY-NC: só uso pessoal. O Qwen3-TTS fica registrado e selecionável por perfil.
   - **Cache:** por utterance, endereçado pelo conteúdo (texto, alvo, voz, engine, revisão, params, seed). Refazer um lote só sintetiza o que não está no cache.
   - **`target_ms`:** só é enviado quando a estimativa passa do orçamento e a engine tem `duration_control`.
   - **Medição e retry:** a duração é sempre medida no core. Áudio vazio, clipping ou mais de 50 % de silêncio geram retry (no máximo 2, com `seed + attempt`).
   - **Falha:** persistindo, `TTS_FAILED` (blocker).
   - **Fora da janela:** `DUB_OVER_WINDOW` (warning).
   - **OOM:** a task falha com `OOM` e pode ser retomada.
6. **Edição.**
   - `babelith dub edit <job> <unit> --text …` grava um `unit_edit` (`adaptation_status = manual`, nunca sobrescrito pelo reprocessamento automático).
   - O lote `adapt`, o lote `tts` dessa unidade e `build_dub_preview` voltam para pending.
   - Só a fala editada é sintetizada de novo.
7. **Prévia.** `build_dub_preview` posiciona os takes no tempo de origem (48 kHz) e escreve o `dub_report.json` com as métricas da §5.5.1. O `export` grava a prévia ao lado das legendas.
8. **Adiado para o M5:**
   - fit/atempo;
   - normalização de loudness por utterance;
   - mix;
   - MKV;
   - outliers de pitch e energia.

## Emendas (gate real do M5, 2026-12-24)

- **§3, prompt `adaptation_v3`.** Os perfis `balanced`, `fast` e `fake` passam a usar o prompt `adaptation_v3` (`config/prompts/adaptation_v3.md`). O runtime `llama_adapt` faz **uma chamada por utterance**, com uma única mensagem curta e resposta em texto puro, e o alvo vai em **palavras**: `floor(palavras × target_syllables ÷ sílabas da tradução)`. O contrato core ↔ runtime não muda: o core continua mandando o lote inteiro, com `target_syllables`, e a validação, os retries (com os motivos em palavras) e o orçamento seguem iguais. `calls` passa a contar as chamadas reais. O `adaptation_v2` continua selecionável por perfil.
  - **Por quê.** No gate EN com a voz calibrada (4,67 síl/s), as 12 falas que precisavam encolher de 9 % a 42 % falharam todas com `OVER_BUDGET`. Medido nas mesmas falas, com o Qwen3.5-9B Q4_K_M (`docs/benchmarks/M5.md`):
    - **lote com o `adaptation_v2`:** 11 das 12 respostas eram cópia exata da tradução. Tirar a cláusula de escape, afrouxar a regra das instruções, desligar o modo JSON ou somar um alvo em palavras não mudou nada (0/12);
    - **o mesmo prompt, uma fala por chamada:** 3/12;
    - **prompt curto, uma fala, alvo em sílabas:** 6/12;
    - **prompt curto, uma fala, alvo em palavras:** 9/12.

    Em nenhuma variante houve violação de números, negações ou idioma.
  - **Custo.** Uma chamada de poucos segundos por fala que não cabe. As que cabem continuam em passthrough, sem LLM.
- **§3, teto de resposta.** Cada chamada tem `max_tokens`: 512 no `v3`; `max(512, 160 × itens)` no `v2`. Uma resposta cortada (`finish_reason = length`) nunca é aproveitada, e a fala falha com o motivo `TRUNCATED`. Sem o teto, um modelo descontrolado (o thinking do Qwen3.5 ligado, em 2026-12-05) enchia os 8192 tokens de contexto, cerca de 3 min por chamada, e todas as falas caíam em `STRUCTURE`.
