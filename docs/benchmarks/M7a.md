# M7a — gate da UI base

**Data:** 2026-12-04. Branch `m7a-ui-base`.

## E2E automatizado (`tests/e2e/test_m7a_ui_e2e.py`)

O teste sobe o `babelith ui` real (perfil `fake`, workspace `ws 明`), compila `web/` e conduz o Chrome pelo Playwright (`web/e2e/m7a.spec.ts`), sem mock de rede. Passos:

1. Entrada pela URL de bootstrap; o Painel mostra o worker "Rodando" (autostart).
2. Autoriza a raiz, navega até `aulas 明 🎨`, faz a prévia de 2 vídeos, importa ("2 importados") e abre o curso, com o nome Unicode igual.
3. Cria os jobs do curso: en → pt-BR, dublagem completa, perfil `fake`.
4. Na Fila, o progresso do primeiro job sobe sem recarregar a página (SSE).
5. Pausa o segundo job, vê "Pausado", retoma e o vê voltar à fila.
6. O primeiro job termina; no detalhe, exporta e vê o `.mkv` na lista de arquivos.
7. Para o worker pela UI e vê "Parado".

| Execução | Resultado |
|---|---|
| 2026-12-04, 3 execuções seguidas | PASS (20–26 s cada) |

## Verificação manual (usuário)

| Item | Estado |
|---|---|
| `babelith ui --install-shortcut` cria o atalho na Área de Trabalho e no Menu Iniciar | NOT_RUN |
| O atalho abre o navegador já autenticado | NOT_RUN |
| Abrir o atalho de novo não cria outro servidor | NOT_RUN |
| Fechar o console do atalho encerra o worker | NOT_RUN |
| Escala do Windows em 125 % e 150 % sem cortes | NOT_RUN |
