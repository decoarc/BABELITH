# BABELITH

Pipeline local (sem APIs pagas) para legendar e dublar aulas em inglês e mandarim para PT-BR.

- Especificação: `docs/SPEC.md`
- Estado atual: `docs/STATUS.md`
- Plano em execução: `docs/superpowers/plans/2026-11-30-m1-fundacao.md`

## Instalação

```bash
uv sync
uv run babelith doctor
```

Requisitos:

- FFmpeg/FFprobe no PATH;
- o Python 3.12 gerenciado pelo `uv`;
- repositório e workspace fora de pastas sincronizadas (OneDrive, Dropbox, Google Drive).

O workspace padrão é `%LOCALAPPDATA%\BABELITH`. Para usar outro, passe `--workspace PATH` ou defina `BABELITH_WORKSPACE`.

O core não instala bibliotecas de IA nem baixa pesos. Cada engine tem seu runtime isolado em `runtimes/<nome>`.

## Fluxo (M1)

```bash
uv run babelith import "D:\Cursos\Pintura" --recursive
uv run babelith jobs create --media <id> --source auto --target pt-BR --mode subtitles --profile fake
uv run babelith worker run --until-idle
uv run babelith jobs status <job-id> --json
```

No M1, o pipeline vai só até a extração de áudio e um ASR fake. Engines reais entram a partir do M2.

## Desenvolvimento

```bash
uv run pytest -m "ffmpeg or not ffmpeg"
uv run ruff check
uv run ruff format --check
uv run pyright
```
