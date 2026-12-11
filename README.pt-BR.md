# BABELITH

[English](README.md) · **Português (Brasil)**

Pipeline local (sem APIs pagas) para legendar e dublar aulas em inglês e mandarim para PT-BR.

- Especificação: `docs/SPEC.md`
- Estado atual: `docs/STATUS.md`
- Plano em execução: `docs/superpowers/plans/2026-12-04-m7a-ui-base.md`

## Capturas de tela

![Fila com três aulas sendo dubladas](docs/images/queue.png)

| Job concluído: pontos de revisão, as doze etapas e a exportação | Importação de um curso a partir de uma pasta autorizada |
|---|---|
| ![Detalhe do job](docs/images/job-detail.png) | ![Importação na Biblioteca](docs/images/library-import.png) |

Capturadas com o perfil `fake` sobre vídeos de teste gerados.

## Instalação

Num clone do repositório, no PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -InstallMissing -Engines faster_whisper,hy_mt2,omnivoice
```

O script confere os pré-requisitos (instala os que faltam com `winget` quando recebe `-InstallMissing`), instala o core, compila a interface, instala os runtimes de engine pedidos (`all` para todos), roda o `babelith doctor` e cria o atalho do desktop (`-NoShortcut` para pular). Sem `-Engines`, só o perfil `fake` funciona. Ele não baixa pesos de modelo.

Ou passo a passo:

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

## Fluxo (M4–M5: dublagem PT-BR e MKV)

```bash
uv run babelith voices add minha-voz --audio ref.wav --text "<transcrição>" --consent "minha voz"
uv run babelith voices calibrate minha-voz      # GPU: rode no seu terminal
uv run babelith jobs create --media <id> --source zh-CN --target pt-BR --mode full --voice minha-voz
uv run babelith worker run --until-idle
uv run babelith dub show <job-id>
uv run babelith dub edit <job-id> <fala> --text "..."   # só essa fala é sintetizada de novo
uv run babelith jobs issues <job-id>          # blockers impedem o export
uv run babelith jobs accept <job-id> <issue> --reason "..."   # aceita uma exceção
uv run babelith export <job-id>                # MKV verificado + legendas + manifesto
```

No modo `full` o export gera um MKV com o vídeo copiado, o áudio original, a dublagem PT-BR (faixa padrão) e as legendas; no modo `audio`, a faixa dublada em FLAC. Nada é sobrescrito e a mídia original nunca é alterada.

A adaptação usa um LLM local (llama.cpp) e o TTS padrão é o OmniVoice. Os pesos do OmniVoice são CC-BY-NC: uso pessoal apenas. A voz do professor nunca é extraída; a referência é sempre uma gravação autorizada. Runbooks: `docs/runbooks/m4-dublagem.md` (adaptação e TTS) e `docs/runbooks/m5-export.md` (encaixe, mixagem e export).

## Interface

```bash
pnpm --dir web install   # uma vez (Node + pnpm)
pnpm --dir web build     # uma vez e após cada atualização
uv run babelith ui       # abre o BABELITH no navegador
uv run babelith ui --install-shortcut   # atalho na Área de Trabalho e no Menu Iniciar
uv run babelith desktop  # abre o BABELITH em janela própria
uv run babelith desktop --install-shortcut  # cria o atalho BABELITH Desktop
```

A interface roda só em `127.0.0.1`, sem nada da internet. Ela tem Painel, Biblioteca (importar pastas autorizadas), Novo job e Fila (pausar, retomar, cancelar, tentar de novo, exportar). No modo desktop, usa uma janela WebView2 no Windows; quando a janela inicia seu próprio servidor, fechá-la também encerra o worker. Runbook: `docs/runbooks/m7-ui.md`.

Na tela de um job com avisos, a revisão aparece antes das etapas e da exportação. A tela mostra os arquivos já exportados mesmo depois de reabrir o BABELITH e oferece **Abrir pasta** para encontrá-los no Explorador de Arquivos. No aplicativo desktop, **Biblioteca → Buscar pasta** abre o seletor nativo; em **Nova tradução**, use **Buscar vídeo** ou arraste um vídeo do Explorador para a área indicada. O vídeo é importado individualmente e os parâmetros do job são revisados antes de criar a tradução.

## Desenvolvimento

```bash
uv run pytest -m "ffmpeg or not ffmpeg"
uv run ruff check
uv run ruff format --check
uv run pyright
pnpm --dir web typecheck && pnpm --dir web lint && pnpm --dir web test && pnpm --dir web build
```

## Licença

O código é [Apache-2.0](LICENSE) (ADR `docs/adr/0010-repository-license.md`). Pesos de modelos, vozes, FFmpeg e llama.cpp não fazem parte do repositório e mantêm as próprias licenças; os pesos do OmniVoice, TTS padrão, são CC-BY-NC (uso não comercial). Veja a tabela em [README.md](README.md#models-and-licenses) e o [`NOTICE`](NOTICE).
