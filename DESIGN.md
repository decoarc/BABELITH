---
name: BABELITH
description: Cinemateca contemporânea para tradução local de vídeo-aulas.
colors:
  paper: "#131e29"
  paper-2: "#1d2b38"
  canary: "#e8b877"
  canary-2: "#f5ca90"
  canary-ink: "#17232e"
  ink: "#f2f3f0"
  ink-2: "#b9c8d2"
  ink-3: "#94a9b7"
  rule: "#344757"
  rule-2: "#536a7c"
  carbon: "#f0b96e"
  carbon-2: "#f9ca8c"
  carbon-wash: "#31404b"
  pencil: "#ff928e"
  pencil-wash: "#3b2932"
  pink: "#382a36"
  pink-ink: "#ffc0c4"
  ok: "#8bd6b4"
  warn: "#f4c579"
typography:
  headline:
    fontFamily: '"Segoe UI Variable Text", "Segoe UI", system-ui, "Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC", sans-serif'
    fontSize: "1.25rem"
    fontWeight: 600
    lineHeight: "1.7rem"
    letterSpacing: "-0.015em"
  title:
    fontFamily: '"Segoe UI Variable Text", "Segoe UI", system-ui, "Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC", sans-serif'
    fontSize: "1.0625rem"
    fontWeight: 600
    lineHeight: "1.55rem"
  body:
    fontFamily: '"Segoe UI Variable Text", "Segoe UI", system-ui, "Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC", sans-serif'
    fontSize: "0.9375rem"
    lineHeight: "1.4rem"
  compact:
    fontFamily: '"Segoe UI Variable Text", "Segoe UI", system-ui, "Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC", sans-serif'
    fontSize: "0.8125rem"
    lineHeight: "1.25rem"
  label:
    fontFamily: '"Segoe UI Variable Text", "Segoe UI", system-ui, "Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC", sans-serif'
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: "1rem"
rounded:
  xs: "2px"
  sm: "6px"
spacing:
  "2": "8px"
  "3": "12px"
  "4": "16px"
  "5": "20px"
  "8": "32px"
  "10": "40px"
  "12": "48px"
components:
  button-primary:
    backgroundColor: "{colors.carbon}"
    textColor: "{colors.canary-ink}"
    rounded: "{rounded.sm}"
    height: "2.375rem"
    padding: "0 0.875rem"
  button-primary-hover:
    backgroundColor: "{colors.carbon-2}"
  button-secondary:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    height: "2.375rem"
    padding: "0 0.875rem"
  button-danger:
    backgroundColor: "transparent"
    textColor: "{colors.pencil}"
    rounded: "{rounded.sm}"
    height: "2.375rem"
    padding: "0 0.875rem"
  button-small:
    rounded: "{rounded.sm}"
    height: "1.875rem"
    padding: "0 0.625rem"
  field:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    height: "2.375rem"
    padding: "0 0.625rem"
  field-small:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    height: "1.875rem"
    padding: "0 0.5rem"
  section:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    padding: "0 0 0.5rem"
---

# Design System: BABELITH

## Overview

**Creative North Star: "Cinemateca contemporânea"**

BABELITH é um arquivo de filmes em trabalho. A interface usa azul grafite profundo, um único plano de trabalho e tipografia marfim para deixar visíveis o próximo passo, a fila e os resultados de cada vídeo. O âmbar concentra a ação principal; cores de estado aparecem onde um trabalho exige atenção.

A composição é de ferramenta de desktop: coluna de navegação persistente, cabeçalho compacto, seções planas separadas por réguas finas e espaço suficiente para nomes longos de arquivos, inclusive CJK. As etapas de processamento formam uma faixa contínua de quadros numerados, com progresso expresso por contagens reais.

**Key Characteristics:**

- Coluna escura persistente e um plano grafite único; seções são um título sobre régua, sem cartões.
- A ação principal de cada página fica no cabeçalho, em âmbar; controles de rotina são contidos e, dentro de linhas, compactos.
- Rótulos curtos em caixa de frase, números alinhados e estados comunicados por palavra e ícone.
- Superfícies planas, divisórias discretas, detalhes técnicos recolhidos e foco de teclado visível.

## Colors

A paleta combina fundos azul grafite, texto marfim e âmbar de ação; verde, coral e rosa escuro se reservam a estados específicos. Os valores normativos estão no frontmatter.

### Primary

- **Âmbar de ação** (`carbon`): botões primários, links, preenchimento do progresso, estado "em execução", ícone do destino ativo na navegação, sublinhado do filtro ativo e contorno de foco. `carbon-2` é o hover do botão primário.
- **Cartaz âmbar** (`canary`): só a marca B da navegação. `canary-ink` dá contraste ao texto sobre âmbar e coral; `canary-2` é a régua superior da tela sem sessão.

### Secondary

- **Verde de execução** (`ok`): worker em andamento, marca superior do quadro de etapa em execução, visto de etapa concluída e resultados criados ou importados.
- **Coral de falha** (`pencil`): erro, ação destrutiva, bloqueio e marca do quadro de etapa falhado. `pencil-wash` sustenta caixas de erro e o fundo de etapas falhadas.
- **Aviso quente** (`warn`): trabalhos concluídos com avisos, ícone de pendência de aviso e atalho de revisão na fila. `pink` e `pink-ink` destacam revisão pendente, linhas da fila que precisam de revisão, pendências abertas de bloqueio ou aviso e a suspensão do worker; não substituem o texto do estado.

### Neutral

- **Grafite de trabalho** (`paper`): fundo de todo o conteúdo, campos e quadros de etapa. `paper-2` não eleva mais painéis: marca o destino ativo, o hover do botão secundário e, a meia opacidade, o hover de linhas.
- **Marfim** (`ink`): títulos e conteúdo prioritário. `ink-2` serve a informações secundárias; `ink-3`, a rótulos, metadados discretos, etapas ainda vazias e placeholders.
- **Régua azul** (`rule`): réguas de seção, linhas de tabela, cabeçalhos, faixa de etapas e borda dos campos compactos. `rule-2` reforça bordas de controles e a área tracejada de vídeo.
- **Lavagem de interação** (`carbon-wash`): seleção de texto e área de importação durante arraste.

**The Status Has a Name Rule.** Todo estado aparece com palavra e ícone ou contagem; a cor reforça a leitura, sem carregá-la sozinha.

## Typography

**Display Font:** Não há fonte de display separada.
**Body Font:** Segoe UI Variable Text, com Segoe UI, fontes do sistema e fallbacks CJK locais.
**Label/Mono Font:** Os rótulos usam a mesma família; números tabulares substituem uma fonte monoespaçada nas contagens.

**Character:** Uma sans humanista de desktop, firme nos títulos e legível em tabelas. A interface privilegia o reconhecimento rápido de estado e mantém os nomes de mídia como conteúdo principal.

### Hierarchy

- **Headline** (600; `1.25rem`; `1.7rem`; tracking `-0.015em`): título de página no cabeçalho, truncado com o texto completo no título do elemento. Só a tela sem sessão usa um título maior (`1.625rem`).
- **Title** (600; `1.0625rem`; `1.55rem`): nome do vídeo ou curso escolhido no formulário de nova tradução.
- **Body** (`0.9375rem`; `1.4rem`): texto corrente da interface.
- **Compact** (`0.8125rem`; `1.25rem`): títulos de seção (600), navegação (500), botões, conteúdo tabular e descrições densas.
- **Label** (500; `0.75rem`; `1rem`; `ink-3`; caixa de frase, sem tracking): rótulos de campo. Cabeçalhos de coluna usam o mesmo rótulo em 600.

**The Readable Filename Rule.** Nomes de mídia conservam seu texto original e recebem espaço prioritário; em linhas estreitas podem truncar visualmente, com acesso ao nome completo pelo título do elemento.

## Layout

O shell ocupa a altura da janela e mantém a navegação fixa à esquerda. A coluna mede `14rem` a partir de `900px` e se reduz a um trilho de `4rem` em janelas mais estreitas; os rótulos continuam disponíveis aos leitores de tela e pelo título dos links. A marca da coluna ocupa uma faixa de `4rem` com régua inferior, alinhada ao cabeçalho da página: altura mínima de `4rem`, uma única borda inferior, sem faixa tingida, título centrado verticalmente e ações à direita. O conteúdo usa recuo horizontal de `2rem`.

O painel começa pela ação "Nova tradução" no cabeçalho. A partir de `xl` passa a duas colunas (`1.7fr` e mínimo de `18rem`, intervalo de `48px`): à esquerda, aviso de fila quando houver, a tabela "Trabalhos recentes" (até 6 linhas com nome, modo e idiomas, estado e progresso) e a lista "Por estado"; à direita, a lista de definições "Sistema" (biblioteca, espaço de trabalho, revisão) e o diagnóstico. Seções empilhadas se separam por `40px`. O formulário de nova tradução limita sua largura a `56rem` e organiza campos em linhas de rótulo e controle. Tabelas mantêm dados densos e cedem colunas secundárias: na fila, Modo some abaixo de `xl` (passa à linha de metadados do nome) e Prioridade abaixo de `lg`. Na faixa de etapas cabem 3 quadros por linha no menor tamanho, 6 a partir de `sm` e 12 em `2xl`.

## Elevation & Depth

O sistema não usa sombras nem painéis elevados. A profundidade vem só da coluna lateral mais escura; o conteúdo é um plano único, organizado por réguas finas. Alertas usam lavagens contidas. Não há brilho ou textura cinematográfica.

**The Flat Archive Rule.** Seções de trabalho repousam no plano da interface: um título sobre régua fina, sem fundo, caixa, raio ou sombra. Contêineres não se aninham.

## Shapes

Controles, destinos da navegação, marca B, faixa de etapas e área de vídeo têm cantos de `6px`. O raio de `2px` aparece em barras de progresso, no realce de revisão e no foco. Réguas sólidas separam seções, linhas e quadros; a borda tracejada de `1px` marca apenas a área de soltar vídeo.

## Components

### Buttons

- **Shape:** altura de `2.375rem`, cantos de `6px`, texto semibold e padding horizontal de `0.875rem`.
- **Primary:** âmbar de ação com texto escuro; o hover clareia para `carbon-2`. É a ação principal da página, posta no cabeçalho.
- **Secondary:** fundo transparente, texto marfim e borda `rule-2`; o hover preenche com `paper-2` e reforça a borda.
- **Danger:** contorno e texto coral em repouso; hover ou foco preenchem de coral. Na fila, a confirmação de cancelamento aparece como passo separado.
- **Small:** dentro de linhas de tabela, de pendências, do worker e do cabeçalho de detalhe, o mesmo botão mede `1.875rem`, com padding de `0.625rem` e peso 500.
- **Focus / Disabled:** o foco visível usa contorno âmbar de `2px` com deslocamento de `2px`; controles desabilitados ficam a `55%` de opacidade. Transições de cor duram `150ms` com `ease-out-expo`.

### Cards / Containers

- **Seção:** título compacto semibold sobre régua `rule`, com `8px` abaixo do título e `12px` até o conteúdo; ações discretas da seção (link "Ver fila", "Verificar de novo") ficam à direita do título. Não há cartões no sistema.
- **Lista de definições:** no painel, nome à esquerda (`8.5rem`, `ink-2`) e valor à direita, linhas separadas por régua.
- **Detalhes técnicos:** no trabalho, tarefas e eventos ficam num bloco recolhido com seta que gira e contagem de tarefas; códigos de pendência e chaves de unidade aparecem só como dica de título.

### Inputs / Fields

- **Style:** campo escuro `paper`, borda `rule-2`, cantos de `6px`, altura de `2.375rem` e texto compacto.
- **Focus / Error:** hover reforça a borda, foco usa borda e contorno âmbar, `aria-invalid` usa borda coral. O select mantém seta SVG local.
- **Small:** dentro de linhas, o campo mede `1.875rem`, fundo transparente e borda `rule`.
- **Form rows:** rótulo em caixa de frase ocupa a coluna esquerda (`10rem`); régua fina separa as linhas.

### Navigation

A coluna lateral usa fundo mais escuro que o conteúdo. Cada destino mede `2.25rem`, combina ícone e nome em texto compacto 500 e tem cantos de `6px`; a rota ativa ganha preenchimento `paper-2`, texto marfim e ícone âmbar. Em largura estreita, fica o ícone e o nome permanece acessível. O estado e o controle do worker, em botões compactos, permanecem ao pé da coluna.

### Status, Progress & Stage Frames

O estado do job combina ícone, palavra e tom semibold; revisão pendente ganha fundo `pink`. A barra de progresso é fina, em âmbar, com contagem de tarefas em algarismos tabulares numa largura fixa de `7.5rem`, para que as barras se alinhem entre linhas; quando o total é desconhecido, mostra faixa animada e rótulo indeterminado.

As etapas formam uma faixa contínua: quadros separados por régua de `1px`, contorno externo com cantos de `6px`. Cada quadro traz número e nome; etapas iniciadas mostram a contagem feita/total, concluídas mostram um visto verde e ficam quietas, vazias recuam para `ink-3`. Só o que se move ou falhou ganha marca superior de `2px`: verde em execução, coral na falha, que também recebe fundo `pencil-wash`. Lacuna conhecida: a API não expõe aviso por etapa (só feitas, total, em execução e falhas), então não existe marca de aviso no quadro.

**The Quiet Completion Rule.** Concluído é o estado de repouso: um visto discreto, sem marca nem fundo. Cor de faixa fica para o que está em andamento ou exige ação.

### Issues

Pendências listam ícone, mensagem e uma linha de severidade e tempo. Só pendências abertas de bloqueio ou aviso recebem a lavagem `pink`; informativas não. O filtro de estado usa abas de texto com sublinhado âmbar de `2px` na ativa.

### Video Picker

A área para vídeo tem borda tracejada de `1px` em `rule-2`, cantos de `6px`, sem fundo, com ícone em linha e instrução explícita. Durante arraste, borda âmbar e lavagem `carbon-wash` marcam o alvo. O botão para escolher arquivo só aparece no contexto desktop que oferece o diálogo local. A alternativa pela biblioteca é uma frase com link em linha.

## Do's and Don'ts

### Do:

- **Do** usar o âmbar para a ação principal e o progresso, mantendo as ações de rotina em botões de contorno e, dentro de linhas, em controles compactos.
- **Do** manter nomes originais de arquivos, inclusive CJK, e mostrar contagens numéricas tabulares quando houver progresso real.
- **Do** comunicar falha, revisão, execução e conclusão com palavra e ícone além da cor.
- **Do** recolher dados técnicos (tarefas, eventos, códigos internos) atrás de um bloco de detalhes ou de uma dica de título.
- **Do** preservar o foco visível e o comportamento de redução de movimento do stylesheet.

### Don't:

- **Don't** adicionar sombras, brilho, granulação falsa ou bobinas decorativas à interface.
- **Don't** envolver seções de trabalho em cartões com fundo, borda ou raio, nem aninhar contêineres.
- **Don't** transformar status em pontos coloridos sem nome ou progresso em porcentagem fictícia.
- **Don't** usar uma cor de erro como chamada principal para trabalho normal.
