# Runbook M7 — interface local

## Instalar (uma vez)

```bash
uv sync
pnpm --dir web install
pnpm --dir web build
```

O `build` gera `web/dist`. Sem ele, `babelith ui` sai com código 3 e mostra estes comandos. Rode o build de novo depois de atualizar o repositório.

## Abrir

```bash
uv run babelith ui                    # abre o navegador já autenticado
uv run babelith ui --no-browser       # só imprime a URL de entrada
uv run babelith ui --port 8800        # outra porta (padrão: ui.port = 8765)
uv run babelith ui --install-shortcut # cria o atalho BABELITH na Área de Trabalho e no Menu Iniciar
uv run babelith desktop               # abre uma janela desktop (WebView2 no Windows)
uv run babelith desktop --install-shortcut # cria o atalho BABELITH Desktop
```

O atalho roda `uv run --project <repo> babelith ui` num console minimizado. **Fechar esse console encerra o servidor e o worker.** O worker termina a tarefa em andamento quando dá (até `ui.worker_stop_timeout_s`, 120 s); depois disso, é encerrado.

O atalho desktop roda `uv run --no-sync --project <repo> babelith desktop` e abre a mesma interface em uma janela própria. Instale as dependências com `uv sync` antes de usar o atalho pela primeira vez. Se ele iniciar o servidor, fechar a janela encerra o servidor e o worker; se o servidor já estava aberto pelo atalho do navegador, a janela se conecta a ele e fechá-la não interrompe o servidor existente. No Windows, a janela usa o WebView2 Runtime.

Na tela do job com avisos, a revisão vem antes das etapas e da exportação. **Exportação** lista arquivos de exportações anteriores e o botão **Abrir pasta** mostra a pasta de saída. A revisão carrega os avisos em páginas de 100; use **Carregar mais avisos** para ver os próximos. Depois de atualizar o código enquanto a UI já está aberta, feche e reabra o servidor para ativar as novas rotas da API.

Na janela desktop, **Biblioteca → Buscar pasta** abre o diálogo de pastas do sistema. Em **Nova tradução**, **Buscar vídeo** abre o diálogo de arquivos; também é possível soltar um vídeo MP4, MKV, MOV, AVI ou WebM na área indicada. O aplicativo autoriza a pasta do vídeo, importa apenas esse arquivo e apresenta idioma, modo, perfil e voz antes da criação do job. A versão no navegador mantém a seleção de cursos e vídeos já importados pela Biblioteca.

- Uma instância por workspace: abrir o atalho de novo só abre outra aba no servidor que já roda (`<workspace>/ui/server.json`).
- Se a porta 8765 estiver ocupada, o servidor tenta até +20 e grava a porta escolhida em `server.json`.
- Com `ui.autostart_worker: true` (o padrão), o worker sobe junto. Também dá para iniciá-lo e pará-lo pelo trilho lateral.

## Segurança

- O servidor escuta só em `127.0.0.1` e recusa qualquer outro `Host` com 400.
- A entrada é por um código de uso único (60 s), trocado por um cookie de sessão `HttpOnly; SameSite=Strict`. O segredo da sessão vive só na memória do servidor.
- Mutações exigem também o `Origin` do próprio servidor e o header `X-Babelith: 1`. Assim, outra página aberta no navegador não consegue disparar ações.
- Não há CORS nem documentação da API exposta. Nenhum recurso vem da internet: fontes, ícones e scripts saem de `web/dist`.
- O navegador de pastas só lê dentro das **pastas autorizadas** (Biblioteca → Pastas autorizadas). Caminhos com `..`, links e junctions são recusados.

## Situações comuns

| Situação | O que aparece | O que fazer |
|---|---|---|
| Servidor reiniciado com a aba aberta | "Sessão expirada. Feche esta aba e abra o BABELITH pelo atalho." | Abrir pelo atalho (ou `babelith ui`) |
| Worker iniciado no terminal (`babelith worker run`) | Worker "Rodando no terminal", sem botões | Controlar pelo terminal; a UI acompanha |
| Worker caiu (crash, OOM, kill) | Worker "Parado" e "Saiu com código N" | "Iniciar worker" |
| Fila suspensa por disco ou quota | Painel: "Fila suspensa: …" | `uv run babelith gc` no terminal (a limpeza pela UI fica para o M7b) |
| Banco ocupado durante uma ação | "O banco está ocupado pelo worker…" (503 `DB_BUSY`) | Tentar de novo em alguns segundos |

## Desenvolvimento da UI

```bash
uv run babelith ui --no-browser   # backend em 127.0.0.1:8765
pnpm --dir web dev                # Vite em :5173, com proxy de /api, /auth e /health
```

Para entrar pelo Vite, abra a URL de bootstrap que o `babelith ui --no-browser` imprime e troque a porta por 5173. Depois de mudar a API, regenere o OpenAPI e os tipos:

```bash
uv run python scripts/m7/export_openapi.py
pnpm --dir web gen:api
```

Verificação: `pnpm --dir web typecheck`, `lint`, `test` e `build`. O e2e real roda com `uv run pytest tests/e2e/test_m7a_ui_e2e.py`. Ele usa o Chrome instalado (`channel: "chrome"`); não rode `playwright install`.
