# Product

<!-- impeccable:product-schema 1 -->

> Escrito em 2026-12-04 sem entrevista: o usuário pediu para seguir sem novas perguntas. Tudo abaixo vem de `docs/SPEC.md` e `docs/adr/0009-m7-local-ui.md`; o que não está lá vem marcado como *(inferido)*.

## Platform

web

## Users

Uma única pessoa, dona da máquina, que estuda arte (desenho, pintura digital, concept art, composição, anatomia) com cursos em inglês e mandarim e quer assisti-los em PT-BR. Usa Windows 11 num notebook com RTX 4070. O trabalho dela na UI é importar um curso, criar jobs, deixar a fila rodar por horas ou dias e voltar para conferir progresso, falhas e o que precisa de revisão. *(inferido: sessões curtas de verificação entre longos períodos sem olhar, com a UI aberta numa aba ao lado do trabalho.)*

## Product Purpose

Transformar bibliotecas de vídeo-aulas em versões legendadas e dubladas em PT-BR, localmente, sem APIs pagas, preservando os originais. O sucesso é deixar um curso inteiro na fila, fechar ou reiniciar o PC, e retomar só o que falta, sem terminal (M7 é o MVP "utilizável sem terminal").

## Positioning

Processamento durável e honesto no próprio PC: unidades de trabalho com checkpoints, uma engine de GPU por vez, progresso contado em tarefas reais (nunca fictício), e nenhum byte sai da máquina.

## Operating Context

- Servidor só em 127.0.0.1, aberto por um atalho na Área de Trabalho; o worker é filho do servidor.
- Jobs levam de minutos a horas; vídeos de 3 h ou mais são o caso de aceitação.
- Telas do M7a: Dashboard, Biblioteca, Novo job, Fila (com detalhe do job). Editor, Configurações e Exportações ficam para o M7b.
- Nomes de arquivo com espaços, acentos e caracteres CJK são comuns.

## Capabilities and Constraints

- Estados de job: queued, running, paused, needs_review, failed, cancelled, completed (e afins do domínio). Modos: subtitles, audio, full.
- Progresso = tarefas concluídas / total por etapa, rotulado "tarefas", sem ponderação; total desconhecido aparece como indeterminado. ETA e estimativa de disco ficam para o M7b.
- Erros mostram causa e ação (retry, configuração); logs detalhados só sob demanda.
- Nenhum texto de aula aparece em logs ou eventos.
- Offline: nenhuma fonte, ícone ou script de CDN; tudo é servido de `web/dist`.

## Brand Commitments

Nome: BABELITH. Strings da UI em PT-BR, com i18n preparada. Nenhum logo ou paleta existentes.

## Evidence on Hand

Nenhum dado de demonstração real além do que o workspace do usuário contém. Não inventar cursos, métricas ou benchmarks na UI.

## Product Principles

1. Honestidade de estado: mostrar o que o sistema sabe, rotular estimativas, nunca simular progresso.
2. Calma em execução longa: a fila roda por horas; a UI informa sem alarmar e destaca só o que pede ação (falha, revisão).
3. Os originais são sagrados: toda ação destrutiva é explícita e reversível quando possível.
4. Local e privado por construção.

## Accessibility & Inclusion

Teclado completo, labels, foco visível, avisos nunca só por cor, Unicode (incluindo CJK) e escala do Windows (125–150%) (SPEC §11).
