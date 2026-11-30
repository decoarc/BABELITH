# CLAUDE.md — instruções operacionais do BABELITH

- **Fonte de verdade:** `docs/SPEC.md`. Desvios ou decisões novas viram ADR em `docs/adr/` antes de mudar contratos.
- **Estado:** `docs/STATUS.md`. Um milestone por vez; o próximo só começa com a aprovação do usuário.
- **Idioma:** falar com o usuário em PT-BR. Código e mensagens de commit em inglês. Mensagens da CLI em PT-BR.

## Verificação

Rodar sem `rtk` e conferir o exit code:

```bash
uv run pytest -m "ffmpeg or not ffmpeg"; echo "exit=$?"
uv run ruff check; echo "exit=$?"
uv run ruff format --check; echo "exit=$?"
uv run pyright; echo "exit=$?"
```

Testes pulados são reportados, nunca apresentados como sucesso completo. Não declarar sucesso de teste ou benchmark não executado.

## Regras

- **Jobs longos:** GPU, vídeos longos e e2e reais rodam no terminal do usuário. Entregue um script ou comando e acompanhe pelo log, porque o limitador de memória do Claude Code mata processos em background.
- **FFmpeg:** sempre por lista de argumentos, com `-nostdin` e `-n`, nunca `-y`. Originais nunca são escritos.
- **Workspace:** `%LOCALAPPDATA%\BABELITH` ou `BABELITH_WORKSPACE`, fora do Git e de pastas sincronizadas. Pesos e mídia nunca entram no Git.
- **Downloads:** nenhum download de modelo sem aprovação explícita do usuário.
- **Exit codes da CLI:**

  | Código | Significado |
  |---|---|
  | 0 | ok |
  | 2 | entrada inválida |
  | 3 | dependência ou engine indisponível |
  | 4 | execução falhou ou precisa de intervenção |
  | 5 | conflito ou estado incompatível |

- **Logs e eventos:** nunca contêm texto de aula (`redact()`).
- **Licenças:** os pesos do OmniVoice são CC-BY-NC (só uso pessoal). Não copiar código GPL, como o do pyVideoTrans, que é só referência.
