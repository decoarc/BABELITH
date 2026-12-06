# Runbook — encaixe, mixagem e export (M5)

Nos modos `audio` e `full`, os jobs novos seguem:

```
… plan_utterances → adapt × N → tts × N → fit → mix
```

- **`fit`** (CPU, uma task por job): encaixa cada take no tempo de origem.
- **`mix`** (CPU): monta a faixa dublada `dub_track.flac` (estéreo, 48 kHz, −16 LUFS, true peak ≤ −1 dBTP) e o `dub_report.json`.

Jobs criados no M4 mantêm `build_dub_preview` e o export da prévia em WAV. Decisões: ADR `docs/adr/0007-m5-fit-mix-export.md`.

## Política de encaixe

Por take, em ordem de tempo:

1. **Antecipar.** Se o take passa do fim da janela, o início recua até o fim real da fala anterior (nunca antes da janela). O início nunca atrasa.
2. **Acelerar.** Se ainda não cabe, aplica `atempo` (sem mudar o pitch) com a razão mínima, até `max_tempo` (1,15). O take nunca é desacelerado.
3. **Normalizar.** Ganho rumo a −20 dBFS RMS, com teto de pico.
4. **Reencaixe automático.** Se ainda passa da janela, a fala volta à adaptação e ao TTS com um orçamento menor, no máximo `max_fit_regenerations` (2) rodadas. Todas as falas afetadas vão juntas, então o LLM e o TTS carregam uma vez por rodada. O evento `refit` registra a rodada e as contagens.

Falas `manual` (editadas com `dub edit`) só passam pelos passos 1 a 3: o texto delas nunca é trocado.

## Issues

| Código | Severidade | Unidade | Significado | O que fazer |
|---|---|---|---|---|
| `DUB_OVER_WINDOW` | blocker | `fit:<fala>` | as rodadas acabaram (ou a fala é `manual`) e o take ainda passa da janela | `dub edit` com um texto mais curto, ou aceitar a sobreposição |
| `DUB_FAST_SPEECH` | warning | `fit:<fala>` | o TTS teve de comprimir a fala além de `max_tempo` | ouvir a fala; se soar corrida, `dub edit` |

Com um blocker aberto o job fica em `needs_review` e o export é recusado (exit 4).

## Aceitar uma exceção

```powershell
uv run babelith jobs issues <job_id>                       # mostra o id de cada issue
uv run babelith jobs accept <job_id> <issue_id> --reason "sobreposição curta, aceitável"
```

- O status do job é recalculado na hora.
- A justificativa fica só no banco e no manifesto do export, nunca em logs ou eventos.
- Uma sobreposição aceita é somada na mixagem e contada em `overlaps` no `dub_report.json`.

## Export

```powershell
uv run babelith export <job_id>          # --json imprime paths, manifest e dropped
```

Os arquivos vão para `exports\<curso>\<mídia>\pt-BR\r<revisão>\`. Nada é sobrescrito: um segundo export usa o sufixo `-2` no grupo inteiro.

| Modo | Arquivos |
|---|---|
| `full` | `<mídia>.pt-BR.mkv`, legendas `.pt-BR.srt/.vtt` e `.<origem>.srt/.vtt`, `<mídia>.pt-BR.manifest.json` |
| `audio` | `<mídia>.pt-BR.dub.flac`, as mesmas legendas e o manifesto |

**MKV (modo `full`):**

- vídeo `0:v:0` em stream copy, nunca recodificado;
- dublagem como primeira faixa de áudio e única faixa padrão, `title=Dublado PT-BR`, `language=por`; AAC 192k por padrão, ou FLAC com `params.export.audio_codec: flac`;
- áudio original selecionado como segunda faixa, em cópia, `title=Original`, idioma de origem;
- legendas SRT de origem e PT-BR, nenhuma padrão;
- capítulos da origem.

A dublagem recebe o mesmo offset do áudio original (`-itsoffset`), então as duas começam no mesmo instante, mesmo quando o áudio da origem começa depois do vídeo.

**Streams descartados.** Outras faixas de vídeo, áudio, legenda, anexos e dados ficam de fora. Elas aparecem em `dropped` no manifesto e num aviso da CLI (`streams descartados do MKV: audio:2 (und), …`). Uma origem sem vídeo gera um MKV só com áudio e legendas, com aviso.

**Verificações**, antes de renomear o temporário `.partial.mkv`:

- as faixas e os idiomas esperados;
- o hash dos pacotes de vídeo igual ao da origem;
- a duração da dublagem a até **100 ms** da faixa original;
- o SHA-256 da origem inalterado desde a importação. Se mudou, o export é recusado (exit 2): reimporte.

Se qualquer verificação falha, o temporário e os arquivos do grupo já escritos são apagados, e o export sai com exit 4.

**Manifesto** (`schema_version: 1`): job, revisão, modo, perfil e engines; nome e SHA-256 da origem; cada arquivo com SHA-256 e bytes; streams mapeados e descartados; exceções aceitas (`id`, `code`, `unit_key`, `reason`); e `checks` (`video_copy`, `duration_ms_delta`, `source_unchanged`). Nenhum texto de aula.

## Tolerâncias

| Medida | Tolerância |
|---|---|
| Dublagem × áudio original no MKV | ±100 ms |
| Início da dublagem × áudio original (offset) | ±20 ms (teste) |
| Loudness integrado | −16 ± 1 LU |
| True peak | ≤ −1 dBTP (+0,3 dB de folga no gate) |
| Duração da faixa dublada × origem | igual em amostras (verificado no `mix`) |

## Gate do M5 (no seu terminal)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\m5\gate_run.ps1 `
    -Media <aula EN ~10 min> -Media2 <aula ZH ~10 min> -Voice minha-voz
```

Para cada amostra, o runner importa, cria o job `full`, roda o worker, exporta e gera `logs\m5-gate-<job>.md`, com 7 checks PASS/FAIL e as métricas (tempo de `fit`, `mix` e export; rodadas de reencaixe; tempo p50/p90). Se o export for recusado por blocker, o runner segue para a próxima amostra. Nesse caso, revise, aceite ou edite, e então rode de novo:

```powershell
uv run babelith export <job_id> --json > exports.json
uv run python scripts\m5\gate_report.py <job_id> --exports exports.json
```

Depois, abra o MKV num player (VLC, mpv) e confira a troca entre as faixas Original e Dublado PT-BR e as legendas.
