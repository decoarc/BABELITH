# ADR 0005 — Tradução contextual e legendas do M3

- **Status:** aceita (2026-12-01)
- **Contexto:** a spec §5.3 e §5.4 e o gate do M3 (§13) pedem:
  - sentenças como unidades de tradução;
  - tradução com contexto e glossário;
  - nenhuma tradução inventada ou perdida em silêncio;
  - legendas SRT/VTT legíveis.

  O M0 (§2.3 e §6) escolheu o Hy-MT2: o 7B em nf4 no perfil `balanced` e o 1.8B no `fast`. Os templates do model card (Default + Terminology) traduziram sem duplicar unidades.

## Decisões

1. **DAG expandido depois de `segment_sentences`.** O pipeline continua como `merge_transcript → segment_sentences → translate × N → build_subtitles`.
   - O commit (ou cache hit) de `segment_sentences` cria uma task `translate` por lote, com `unit_key` `batch:NNNN`.
   - Cada lote tem 40 unidades (`units_per_task`) e é o checkpoint: um restart não refaz lotes concluídos.
   - A expansão é idempotente. Uma expansão já existente com outra contagem é corrupção (`INVALID_OUTPUT`).
   - `build_subtitles` depende de todos os lotes.
2. **Unidade de tradução = `SentenceUnit` (1:1).** Agrupar em unidades semânticas maiores fica para depois, quando houver medição.
3. **Prompts do model card do Hy-MT2.**
   - Padrão: Default Translation + Terminology. Os termos entram só quando a origem os contém.
   - O contexto (2 sentenças antes, 1 depois) é somente leitura e entra só no template "background" do card. Ele é opt-in (`params.translate.prompt: background`) até ser medido.
   - Amostragem do card (temperature 0,7, top_p 0,6, top_k 20, repetition_penalty 1,05) com `seed` fixa (1234) na fingerprint.
   - `trust_remote_code=False`: o `config.json` do modelo não tem `auto_map` (spec §6.4).
4. **Validação por unidade e retry.**
   - Saída vazia, no alfabeto errado, cópia da origem, repetida, com proporção de tamanho fora da faixa ou com explicação (rótulo com dois-pontos, como "Tradução:") → retry com `seed + attempt`, no máximo 2 retries, no mesmo runtime.
   - Se a falha persistir: `translated_text = null` e a issue `TRANSLATION_MISSING` (blocker). O job termina `needs_review` e a unidade fica fora da legenda de destino. **Nunca inventamos tradução.**
   - Número ou termo do glossário faltando → issue `TRANSLATION_CHECK` (warning), sem retry.
5. **Cues ancoradas nos segmentos.** Uma unidade longa vira várias cues dentro da própria janela. As fronteiras internas encaixam nas fronteiras dos segmentos do ASR, porque o transcript não tem VAD interno e os timestamps por palavra estão desligados.
   - 2 linhas de 42 caracteres (16 para chinês);
   - alerta acima de 17 caracteres por segundo;
   - duração alvo de 1 a 7 s, com extensão de até 1 s no vão;
   - nunca cortamos texto, nunca cruzamos a fronteira da unidade e nunca sobrepomos a próxima cue.
6. **Modo legendas.** SRT e VTT do original e do destino, exportados como sidecars em `exports/`. SRT bilíngue fica para depois.
7. **Idioma validado na criação do job.** Se o idioma não estiver em `languages` das engines `asr`/`translate`, o erro é `UNSUPPORTED_LANGUAGE` (exit 2). Um glossário de outro locale é `INVALID_INPUT`. O glossário vem do perfil ou de `--glossary` (`none` desativa) e entra no snapshot do job com `content_hash`.
8. **Adiado:**
   - restauração de pontuação por LLM para chinês;
   - revisão contextual por LLM;
   - ASS e SRT bilíngue;
   - `UnitEdit` e edição (M7).
