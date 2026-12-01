# BABELITH

Pipeline local (sem APIs pagas) para legendar e dublar aulas em inglês e mandarim para PT-BR.

- Especificação: `docs/SPEC.md`
- Estado atual: `docs/STATUS.md`
- Plano em execução: `docs/superpowers/plans/2026-12-01-m3-traducao-contextual.md`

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

## Fluxo (M3: legendas original e PT-BR)

```bash
uv run babelith import "D:\Cursos\Pintura" --recursive
uv run babelith jobs create --media <id> --source zh-CN --target pt-BR --mode subtitles --profile balanced
uv run babelith worker run --until-idle        # GPU: rode no seu terminal
uv run babelith jobs status <job-id>
uv run babelith jobs issues <job-id>
uv run babelith export <job-id>                # SRT + VTT, original e PT-BR
```

Perfis:

- `balanced`: faster-whisper large-v3 e Hy-MT2 7B (nf4);
- `fast`: large-v3-turbo e Hy-MT2 1.8B;
- `fake`: testes sem GPU.

Os pesos precisam estar provisionados no workspace. O glossário vem do perfil; `--glossary ID` escolhe outro e `--glossary none` desativa.

Operação e issues: `docs/runbooks/m2-asr.md` (transcrição) e `docs/runbooks/m3-legendas.md` (tradução e legendas).

## Desenvolvimento

```bash
uv run pytest -m "ffmpeg or not ffmpeg"
uv run ruff check
uv run ruff format --check
uv run pyright
```
