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
    fontSize: "1.625rem"
    fontWeight: 600
    lineHeight: "2rem"
    letterSpacing: "-0.025em"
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
    fontSize: "0.6875rem"
    fontWeight: 600
    lineHeight: "1rem"
    letterSpacing: "0.08em"
rounded:
  xs: "2px"
  sm: "8px"
  xl: "12px"
  2xl: "16px"
spacing:
  "2": "8px"
  "4": "16px"
  "5": "20px"
  "6": "24px"
  "8": "32px"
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
  field:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    height: "2.375rem"
    padding: "0 0.625rem"
  section:
    backgroundColor: "{colors.paper-2}"
    textColor: "{colors.ink}"
    rounded: "{rounded.2xl}"
    padding: "{spacing.5}"
---

# Design System: BABELITH

## Overview

**Creative North Star: "Cinemateca contemporânea"**

BABELITH é um arquivo de filmes em trabalho. A interface usa azul grafite profundo, painéis planos e tipografia marfim para deixar visíveis o próximo passo, a fila e os resultados de cada vídeo. O âmbar concentra a ação principal; cores de estado aparecem onde um trabalho exige atenção.

A composição é de ferramenta de desktop: coluna de navegação persistente, cabeçalho compacto, superfícies de dados densas e espaço suficiente para nomes longos de arquivos, inclusive CJK. As etapas de processamento formam uma sequência de quadros numerados, com progresso expresso por contagens reais.

**Key Characteristics:**

- Coluna escura persistente, área de trabalho em grafite e cartões azulados.
- Uma ação de início em âmbar se destaca no painel; controles de rotina são contidos.
- Rótulos curtos, números alinhados e estados comunicados por palavra e ícone.
- Superfícies planas, divisórias discretas e foco de teclado visível.

## Colors

A paleta combina fundos azul grafite, texto marfim e âmbar de ação; verde, coral e rosa escuro se reservam a estados específicos. Os valores normativos estão no frontmatter.

### Primary

- **Âmbar de ação** (`carbon`): botões primários, links de abertura, preenchimento do progresso e contorno de foco. `carbon-2` é o hover do botão primário.
- **Cartaz âmbar** (`canary`): grande convite para iniciar uma tradução no painel e marca B da navegação. `canary-ink` dá contraste ao texto; `canary-2` aparece como borda de destaque na tela sem sessão.

### Secondary

- **Verde de execução** (`ok`): worker em andamento e quadros de etapa concluídos ou em execução.
- **Coral de falha** (`pencil`): erro, ação destrutiva e bloqueio. `pencil-wash` sustenta avisos de erro e etapas falhadas.
- **Aviso quente** (`warn`): trabalhos concluídos com avisos e avisos diagnósticos. `pink` e `pink-ink` destacam revisão pendente; não substituem o texto do estado.

### Neutral

- **Grafite de trabalho** (`paper`): fundo do conteúdo, campos e quadros de etapa. `paper-2` eleva os painéis por tom.
- **Marfim** (`ink`): títulos e conteúdo prioritário. `ink-2` serve a informações secundárias; `ink-3`, a metadados discretos e placeholders.
- **Régua azul** (`rule`): divisórias e bordas de painéis. `rule-2` reforça bordas de controles e quadros ainda vazios.
- **Lavagem de interação** (`carbon-wash`): seleção de texto e área de importação durante arraste.

**The Status Has a Name Rule.** Todo estado aparece com palavra e ícone ou contagem; a cor reforça a leitura, sem carregá-la sozinha.

## Typography

**Display Font:** Não há fonte de display separada.
**Body Font:** Segoe UI Variable Text, com Segoe UI, fontes do sistema e fallbacks CJK locais.
**Label/Mono Font:** Os rótulos usam a mesma família; números tabulares substituem uma fonte monoespaçada nas contagens.

**Character:** Uma sans humanista de desktop, firme nos títulos e legível em tabelas. A interface privilegia o reconhecimento rápido de estado e mantém os nomes de mídia como conteúdo principal.

### Hierarchy

- **Headline** (600; `1.625rem`; `2rem`): títulos de página e convite principal. O título de página usa tracking levemente fechado (`-0.025em`).
- **Title** (600; `1.0625rem`; `1.55rem`): chamadas de área e valores de destaque.
- **Body** (`0.9375rem`; `1.4rem`): texto corrente da interface.
- **Compact** (`0.8125rem`; `1.25rem`): botões, conteúdo tabular e descrições densas.
- **Label** (600; `0.6875rem`; `1rem`; tracking `0.08em`; caixa alta): títulos de colunas, campos e identificação do worker.

**The Readable Filename Rule.** Nomes de mídia conservam seu texto original e recebem espaço prioritário; em linhas estreitas podem truncar visualmente, com acesso ao nome completo pelo título do elemento.

## Layout

O shell ocupa a altura da janela e mantém a navegação fixa à esquerda. A coluna mede `14rem` a partir de `900px` e se reduz a um trilho de `4rem` em janelas mais estreitas; os rótulos continuam disponíveis aos leitores de tela e pelo título dos links. O cabeçalho tem altura mínima de `5rem`, borda inferior e título alinhado à base. O conteúdo usa recuo horizontal de `2rem` e vertical de `1.5rem`.

O painel organiza ação e trabalho recente numa coluna principal, com biblioteca, armazenamento, revisão e diagnóstico na coluna de apoio. A grade passa a duas colunas em `lg`; o formulário de novo job limita sua largura a `56rem`. Tabelas mantêm dados densos e rolagem horizontal quando necessário. Na sequência de etapas, cabem 3 quadros por linha no menor tamanho, 6 a partir de `sm` e 12 em `2xl`. Espaçamentos recorrentes de 8, 16, 20, 24 e 32 pixels vêm do uso real do scale utilitário.

## Elevation & Depth

O sistema não usa sombras. A profundidade vem da diferença tonal entre fundo, coluna, cabeçalho e painéis, reforçada por bordas finas. O convite âmbar no painel se destaca pela área de cor; alertas usam lavagens contidas. Não há brilho ou textura cinematográfica.

**The Flat Archive Rule.** Painéis repousam no plano da interface; borda e tom definem separação, sem sombra decorativa.

## Shapes

Os controles e quadros de etapa têm cantos suaves (`8px`). Áreas de importação e cartão de alternativa usam `12px`; painéis de trabalho e o cartão principal usam `16px`. O raio de `2px` aparece em barras de progresso e marcações compactas. Bordas sólidas desenham painéis e tabelas; a borda tracejada marca área de soltar vídeo e etapas ainda vazias.

## Components

### Buttons

- **Shape:** altura compacta de `2.375rem`, cantos de `8px`, texto semibold e padding horizontal de `0.875rem`.
- **Primary:** âmbar de ação com texto escuro; o hover clareia para `carbon-2`.
- **Secondary:** fundo transparente, texto marfim e borda azul; o hover preenche com `paper-2` e reforça a borda.
- **Danger:** contorno e texto coral em repouso; hover ou foco preenchem de coral. Na fila, a confirmação de cancelamento aparece como passo separado.
- **Focus / Disabled:** o foco visível usa contorno âmbar de `2px` com deslocamento de `2px`; controles desabilitados ficam a `55%` de opacidade. Transições de cor duram `150ms` com `ease-out-expo`.

### Cards / Containers

- **Work sections:** fundo `paper-2`, borda `rule`, cantos de `16px` e padding de `20px`; título pequeno, semibold, no topo.
- **Start card:** amplo plano `canary`, texto escuro, cantos de `16px` e botão interno escuro. É a entrada visual dominante do painel.

### Inputs / Fields

- **Style:** campo escuro `paper`, borda `rule-2`, cantos de `8px`, altura de `2.375rem` e texto compacto.
- **Focus / Error:** hover reforça a borda, foco usa borda e contorno âmbar, `aria-invalid` usa borda coral. O select mantém seta SVG local.
- **Form rows:** rótulo em caixa alta ocupa a coluna esquerda; régua fina separa as linhas.

### Navigation

A coluna lateral usa fundo mais escuro que o conteúdo. Cada destino combina ícone e nome; a rota ativa ganha preenchimento `paper-2` e texto marfim. Em largura estreita, fica o ícone e o nome permanece acessível. O estado e o controle do worker permanecem ao pé da coluna.

### Status, Progress & Stage Frames

O estado do job combina ícone, palavra e tom semibold. A barra de progresso é fina, em âmbar, com contagem de tarefas ao lado e algarismos tabulares; quando o total é desconhecido, mostra faixa animada e rótulo indeterminado. Cada etapa ocupa um quadro numerado: vazia com borda tracejada, concluída e em execução em verde, falha em coral. A grade adapta a quantidade de quadros por linha.

### Video Picker

A área para vídeo tem borda tracejada de `2px`, fundo de painel e instrução explícita. Durante arraste, borda âmbar e lavagem `carbon-wash` marcam o alvo. O botão para escolher arquivo só aparece no contexto desktop que oferece o diálogo local.

## Do's and Don'ts

### Do:

- **Do** usar o âmbar para a ação principal e o progresso, mantendo as ações de rotina em botões de contorno.
- **Do** manter nomes originais de arquivos, inclusive CJK, e mostrar contagens numéricas tabulares quando houver progresso real.
- **Do** comunicar falha, revisão, execução e conclusão com palavra e ícone além da cor.
- **Do** preservar o foco visível e o comportamento de redução de movimento do stylesheet.

### Don't:

- **Don't** adicionar sombras, brilho, granulação falsa ou bobinas decorativas à interface.
- **Don't** transformar status em pontos coloridos sem nome ou progresso em porcentagem fictícia.
- **Don't** usar uma cor de erro como chamada principal para trabalho normal.
