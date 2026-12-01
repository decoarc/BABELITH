# BABELITH

Pipeline local (sem APIs pagas) para legendar e dublar aulas em inglês e mandarim para PT-BR.

- Especificação: `docs/SPEC.md`
- Estado atual: `docs/STATUS.md`
- Plano em execução: `docs/superpowers/plans/2026-11-30-m2-transcricao-robusta.md`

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

## Fluxo (M2: transcrição e SRT original)

```bash
uv run babelith import "D:\Cursos\Pintura" --recursive
uv run babelith jobs create --media <id> --source zh-CN --target pt-BR --mode subtitles --profile balanced
uv run babelith worker run --until-idle        # GPU: rode no seu terminal
uv run babelith jobs status <job-id>
uv run babelith jobs issues <job-id>
uv run babelith export <job-id> --format srt
```

O perfil `balanced` usa o faster-whisper large-v3 com os pesos já provisionados no workspace; o `fast` usa o large-v3-turbo; o `fake` serve para testes sem GPU. Operação e issues: `docs/runbooks/m2-asr.md`.

## Desenvolvimento

```bash
uv run pytest -m "ffmpeg or not ffmpeg"
uv run ruff check
uv run ruff format --check
uv run pyright
```
