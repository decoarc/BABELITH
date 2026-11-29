# BABELITH

Pipeline local (sem APIs pagas) para legendar e dublar aulas em inglês e mandarim para PT-BR.
Especificação: `SPEC.md`. Plano atual: `docs/superpowers/plans/2026-11-29-m0-viabilidade.md`.

## Desenvolvimento

```bash
uv sync
uv run pytest
uv run babelith version
```

Requer FFmpeg no PATH e o Python 3.12 gerenciado pelo `uv`. Não use pastas sincronizadas (OneDrive, Dropbox).
