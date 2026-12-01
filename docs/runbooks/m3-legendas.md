# Runbook — legendas PT-BR (M3)

O pipeline de cada job no modo legendas é:

1. a transcrição do M2: `extract_audio` → `plan_chunks` → `asr` × chunk → `merge_transcript`;
2. `segment_sentences`: agrupa os segmentos em sentenças (pausa ≥ 700 ms, máximo de 15 s);
3. `translate`: uma task por lote de 40 sentenças, com o Hy-MT2 carregado uma vez;
4. `build_subtitles`: gera o SRT e o VTT do original e do PT-BR.

Para os detalhes, veja a ADR `docs/adr/0005-m3-translation.md`.

## Pré-requisitos

- Os pesos já provisionados em `<workspace>\models`:
  - `hy-mt2-7b` (perfil `balanced`, 4 bits nf4);
  - `hy-mt2-1.8b` (perfil `fast`);
  - os do ASR, como no M2.

  Nada é baixado automaticamente. Sem pesos, `jobs create` falha com `MODEL_NOT_INSTALLED` (exit 3).
- O runtime isolado instalado: `uv sync --project runtimes/hy_mt2` (uma vez).

## Fluxo

```powershell
uv run babelith import "D:\Cursos\Pintura\aula 01.mp4" --json
uv run babelith jobs create --media <media_id> --source zh-CN --target pt-BR --profile balanced
uv run babelith worker run --until-idle         # GPU: rode no seu terminal
uv run babelith jobs status <job_id>
uv run babelith jobs issues <job_id>            # o que revisar
uv run babelith export <job_id>                 # SRT + VTT, original e PT-BR
```

- **Idiomas:** o idioma de origem e o de destino são conferidos na criação do job. Um idioma que as engines não suportam (por exemplo `--source ja`) é recusado com `UNSUPPORTED_LANGUAGE` (exit 2), antes de entrar na fila.
- **Outro destino** (por exemplo `--target en` para a mesma aula): o ASR, o merge e as sentenças são reaproveitados do cache; só a tradução e as legendas rodam de novo.
- **Interromper a qualquer momento:** o próximo `worker run` retoma no primeiro lote não concluído. Lotes concluídos nunca são refeitos.
- **Export:** grava em `exports\<curso>\<mídia>\<locale de destino>\r<revisão>\`:
  - `<mídia>.<origem>.srt` e `.vtt`, a legenda original;
  - `<mídia>.<destino>.srt` e `.vtt`, a legenda traduzida.

  Use `--format srt|vtt|all` (padrão `all`). Nunca sobrescreve: um novo export vira `<mídia>-2.<locale>.<ext>`.

## Glossário

- O glossário vem do perfil (`params.glossary.id`). O padrão é `config/glossaries/digital-painting-en-zh-ptbr.yaml`, para destino pt-BR.
- `--glossary <id>` escolhe outro e `--glossary none` desativa.
- Um glossário de outro idioma de destino só é recusado quando você o escolhe com `--glossary`. O do perfil é ignorado em silêncio (o snapshot do job mostra `glossary: null`).
- O glossário é um arquivo YAML editável. Cada entrada tem `source`, `source_locale` e `preferred`. Os termos 线稿, 立绘 e 故事版 foram propostos no M3 (`notes: proposto no M3, revisar`) e precisam da sua revisão.
- A versão e o `content_hash` do glossário entram no snapshot do job e na fingerprint da tradução: editar o glossário refaz a tradução, não o ASR.

## Issues de revisão

| Código | Severidade | Significa | O que fazer |
|---|---|---|---|
| `TRANSLATION_MISSING` | blocker | O modelo não devolveu tradução válida após 2 novas tentativas (saída vazia, no alfabeto errado, cópia da origem, repetida ou com explicação). A sentença **ficou fora da legenda PT-BR**. | O job termina `needs_review`. Traduza o trecho à mão (horário e texto original na issue) ou recrie o job. Edição pela UI fica para o M7. |
| `TRANSLATION_CHECK` | warning | Número ou termo do glossário ausente ou a mais na tradução. A tradução **ficou** na legenda. | Confira o trecho. Um número escrito por extenso ("três" em vez de "3") também gera aviso. |
| `SUBTITLE_READABILITY` | info | Legendas acima de 17 caracteres por segundo ou com menos de 1 s. | Não muda o estado do job. Aulas faladas rápido geram muitas. |

`needs_review` ainda exporta: o `export` avisa no terminal quantas unidades ficaram sem tradução.

## Gate do M3

No seu terminal, com uma aula em inglês e uma em chinês (cerca de 10 min cada):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\m3\gate_run.ps1 `
    -Media "C:\DEV\BABELITH\vids\01 Intro and Lineart.mp4" `
    -Media2 "C:\DEV\BABELITH\vids\01..第一课线稿以及线稿的重要性_1.mp4"
```

Para cada amostra, o script:

1. cria o job PT-BR e roda o worker;
2. cria um segundo job com outro destino, para conferir o reaproveitamento do ASR;
3. exporta as legendas;
4. gera o relatório `<workspace>\logs\m3-gate-<job>.md`, sem texto da aula;
5. gera a planilha `<workspace>\review\<job>-revisao.csv`.

**Revisão humana.** Abra a planilha no Excel e preencha `fidelidade 1-5`, `numeros ok (s/n)`, `termos ok (s/n)` e `comentario`. A spec pede números e glossário revisados, e essa parte do gate é sua. A planilha contém texto da aula: ela fica no workspace, fora do Git. Cole o resumo em `docs/benchmarks/M3.md`.

Para um smoke rápido de GPU (um load, 20 sentenças):

```powershell
uv run python scripts\m3\smoke_mt.py --model hy-mt2-7b --units 20 --lang zh
$env:BABELITH_GPU_TESTS = "1"; uv run pytest tests/integration/test_hy_runtime.py -m gpu -v
```

## Problemas comuns

| Sintoma | Causa | O que fazer |
|---|---|---|
| `UNSUPPORTED_LANGUAGE`, exit 2, no `jobs create` | idioma fora de `languages` das engines | Use en, zh ou pt. |
| `INVALID_INPUT` "glossário … é para …" | `--glossary` de outro idioma de destino | Escolha outro glossário ou use `--glossary none`. |
| task `translate` com `OOM` | VRAM insuficiente para o 7B | Feche outros programas que usam a GPU ou use `--profile fast` (1.8B). |
| muitas `TRANSLATION_MISSING` | o modelo responde fora do formato | Veja os códigos na issue e o log `<workspace>\logs\runtimes\hy_mt2-*.log`. Teste o template `background` (`params.translate.prompt`) num perfil próprio. |
