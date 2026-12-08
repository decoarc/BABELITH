# ADR 0010 — Licença do repositório

- **Status:** aceita (2026-12-08). O usuário escolheu Apache-2.0.
- **Contexto:** o spec (§ segurança e licenças) deixava a licença do repositório "ainda não definida pelo responsável". O repositório é público, e sem licença ninguém pode usar, modificar ou redistribuir o código.

## Decisão

1. O código do BABELITH (`src/`, `runtimes/`, `scripts/`, `tests/`, `web/`, `config/` e `docs/`) fica sob **Apache-2.0** (`LICENSE`), com o aviso em `NOTICE`.
2. A licença cobre só o que está no repositório. Pesos de modelos, vozes de referência, FFmpeg e llama.cpp não fazem parte dele e mantêm as próprias licenças. A tabela fica no README, na seção de modelos.
3. Os pesos do OmniVoice são **CC-BY-NC**: os perfis `balanced` e `fast` usam esse TTS por padrão, então a dublagem padrão é só para uso não comercial. O Qwen3-TTS (Apache-2.0) continua selecionável por perfil.

## Consequências

- Contribuições entram sob Apache-2.0 (cláusula 5 da licença).
- Código GPL continua proibido de entrar no repositório (o pyVideoTrans é só referência), porque não é compatível com distribuir o todo como Apache-2.0.
- Isto não é avaliação jurídica. O uso de mídia e vozes de terceiros continua sob responsabilidade de quem processa.
