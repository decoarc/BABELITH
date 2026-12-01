# ADR 0002 — Exit codes da CLI

- **Status:** aceita (2026-11-30)
- **Contexto:** a spec §10.1 fixa os códigos 0, 2, 3 e 4 e pede que os demais sejam definidos no M1.

## Decisão

| Código | Significado | Exemplos |
|---|---|---|
| 0 | sucesso | `jobs create` devolve 0 pela criação, mesmo sem processamento concluído |
| 2 | entrada inválida | `INVALID_INPUT`, `UNSUPPORTED_LANGUAGE`, `NO_AUDIO_STREAM`; caminho inexistente; locale inválido; job ou mídia inexistente |
| 3 | dependência indisponível | `MODEL_NOT_INSTALLED`, `ENGINE_INCOMPATIBLE`; `doctor` com FAIL |
| 4 | execução falhou ou precisa de intervenção | importação com itens que falharam; worker já em execução no workspace |
| **5** | **conflito ou estado incompatível** (novo) | chave de idempotência reutilizada com outro pedido; pausar ou cancelar um job terminal; retry de job que não está `failed` |

O conflito é levantado como `JobConflict`, que estende `BabelithError` com `details["exit"] = 5`. A CLI respeita `details["exit"]` antes de mapear pelo código de erro.

## Consequências

- Scripts conseguem distinguir "tente de novo com outra chave ou estado" (5) de entrada inválida (2).
- O código 5 corresponde ao HTTP 409 da API futura (§10.2).
