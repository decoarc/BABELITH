# BABELITH — Especificação técnica e de produto

**Versão:** 1.0 · **Data:** 2026-11-29 · **Status:** proposta para implementação incremental  
**Nome do projeto:** BABELITH  
**Público:** desenvolvedor responsável e agentes de implementação (Claude Code ou equivalente)

## 0. Como utilizar esta especificação

Este documento é a fonte de verdade inicial para o produto. O arquivo `CLAUDE.md` (a criar no M1, ainda inexistente) conterá as instruções operacionais do agente; este arquivo será movido para `docs/SPEC.md` no M1, conforme §4.1. Implementar um milestone por vez, começando por M0. Registrar decisões novas ou desvios em ADRs antes de alterar contratos. Não confundir modelos candidatos com modelos já aprovados: a seleção final depende de testes reais na máquina-alvo. Não declarar sucesso de benchmarks ou testes não executados.

**Convenções:** MUST = obrigatório; SHOULD = recomendado; MAY = opcional. Os números de configuração abaixo são defaults propostos para medir e ajustar, e não resultados de benchmark. A implementação deve privilegiar simplicidade, reprodutibilidade e operação sem serviços pagos.

## 1. Visão e problema

BABELITH é uma aplicação local-first de localização audiovisual para transformar bibliotecas de vídeos educacionais em versões traduzidas, legendadas e dubladas, preservando sua qualidade pedagógica e a mídia original. O caso inicial são aulas de desenho, pintura digital, concept art, composição e anatomia em inglês, mandarim e outros idiomas, com destino prioritário ao português brasileiro.

O sistema anterior baseado em Whisper apresentou demora e falhas em vídeos de mais de três horas. A solução não é simplesmente substituir o ASR: a arquitetura precisa controlar unidades de trabalho, checkpoints, recursos de hardware, sincronização e qualidade de tradução e voz. O usuário deve poder deixar um curso inteiro na fila, fechar ou reiniciar a aplicação e retomar apenas o que falta.

### 1.1 Objetivos

- Zero despesas obrigatórias com APIs, assinaturas, hospedagem ou licenças de software para o fluxo pessoal local; energia e armazenamento são custos reais, não incluídos nessa meta.
- Importação de vídeos e diretórios, inclusive caminhos Windows com espaços, acentos e caracteres CJK.
- Detecção automática e seleção explícita de idioma original e destino; inglês/mandarim → PT-BR é a primeira matriz de suporte validada.
- Transcrição com timestamps, tradução contextual, legendas e dublagem natural, com edição e reprocessamento seletivo.
- Processamento durável de vídeos longos (teste de aceitação com ≥3 h), independente de uma única chamada ao modelo; suporte a durações maiores sujeito à capacidade de armazenamento e aos testes.
- Exportação da mídia com áudio original e dublado selecionáveis, além de áudio e legendas avulsos; nunca alterar os originais.
- Operação sem rede após provisionamento explícito dos modelos, dependências e vozes; sem telemetria ou envio automático de arquivos.
- Arquitetura de adaptadores intercambiáveis, evitando dependência de um modelo ou fornecedor.

### 1.2 Não objetivos do MVP

Não implementar lip sync, modificação visual, OCR de texto na tela, tradução ao vivo, scraping de cursos, quebra de DRM, treinamento de modelos, SaaS, usuários multi-tenant, distribuição comercial, processamento distribuído, Kubernetes, Redis ou integração obrigatória com serviços externos. Não prometer tradução perfeita nem naturalidade equivalente a um serviço pago. Separação de voz/música, diarização avançada e empacotamento desktop são incrementos posteriores. A clonagem de voz de terceiros não é um requisito do MVP; apenas perfis vocais autorizados em fase posterior.

### 1.3 Cenários de uso

1. Importar uma aula em mandarim de 3 h, selecionar PT-BR, glossário de pintura e voz nativa, processar e obter MKV mais SRTs.
2. Importar uma pasta de curso, excluir arquivos indesejados, ordenar a fila, escolher modo balanceado e retomar após desligamento do PC.
3. Identificar um termo mal traduzido, editar a tradução de uma fala e regerar somente o áudio correspondente e os artefatos dependentes.
4. Exportar apenas legendas ou áudio dublado, preservando o vídeo original e economizando espaço.
5. Alterar o destino ou perfil de voz de um vídeo já transcrito e reutilizar os artefatos independentes da alteração.

## 2. Requisitos e restrições do ambiente

| Item | Ambiente de referência |
|---|---|
| SO prioritário | Windows 11 nativo; Linux como segundo alvo |
| CPU | Intel Core Ultra 9 185H, 16C/22T |
| RAM | ~34 GB |
| GPU | RTX 4070 Laptop, 8 GB VRAM |
| Armazenamento | configurável; disponibilidade histórica ~108 GB, medir novamente antes de baixar modelos |
| Rede | necessária para instalação e download voluntário; dispensável na execução local |
| Python | núcleo 3.12 se compatível; ambientes de engine podem usar versões próprias, documentadas e fixadas |
| Interface | CLI no núcleo; web local com React/TypeScript posteriormente |
| Localização do repositório | fora de pastas sincronizadas (OneDrive, Dropbox, Google Drive), ex.: `C:\dev\babelith`; o repositório atual está em OneDrive e deve ser movido antes do M1 |

MUST rodar com uma única tarefa de inferência GPU ativa por vez no perfil padrão. A VRAM não é compartilhada arbitrariamente com Ollama, ComfyUI ou jogos. Detectar GPU, drivers, CUDA, FFmpeg e engines na inicialização (`doctor`). O runtime não pode presumir que possuir driver NVIDIA garante a compatibilidade de todas as bibliotecas CUDA/cuDNN. Testar em Windows; WSL2 é fallback documentado, não dependência obrigatória. Pastas sincronizadas não são suportadas para repositório, ambientes virtuais (`.venv`, runtimes), workspace, cache de modelos ou banco: sincronizar dezenas de milhares de arquivos causa locks durante instalação, corrupção de `.git` e lentidão; `doctor` MUST alertar se algum desses caminhos estiver em OneDrive/Dropbox/Google Drive. CUDA no Windows nativo é o ponto de falha mais provável: CTranslate2 (Faster-Whisper) exige DLLs cuBLAS/cuDNN compatíveis no `PATH` ou instaladas via pacotes `nvidia-*`, enquanto runtimes PyTorch trazem suas próprias bibliotecas CUDA; `doctor` MUST carregar cada runtime de engine e executar um kernel mínimo na GPU, reportando versão de driver, CUDA e cuDNN efetivamente carregadas, em vez de só detectar o driver. Não instalar Docker Desktop para o MVP. Permitir CPU apenas quando o adapter suportar e o usuário aceitar desempenho potencialmente inferior; nunca trocar silenciosamente para um backend remoto.

### 2.1 Requisitos não funcionais

| ID | Requisito | Verificação |
|---|---|---|
| NFR-01 | Zero APIs obrigatórias; modo local sem saída de rede | teste após provisionamento, bloqueio de rede no ambiente de teste |
| NFR-02 | Durabilidade de checkpoints | interrupção forçada e restart; hashes de blocos concluídos preservados |
| NFR-03 | Limite de memória | benchmark no alvo, uma engine por vez, OOM controlado sem loop infinito |
| NFR-04 | Integridade | originais nunca escritos; verificação FFprobe, hashes e manifesto de saída |
| NFR-05 | Observabilidade | status, tentativas, estágio, progresso, logs, RTF, avisos de qualidade |
| NFR-06 | Reprodutibilidade | lockfiles, versões, revisões de modelos e configuração efetiva persistidas |
| NFR-07 | Privacidade | bind loopback, sem telemetria e sem upload no modo local; logs sem texto sensível por padrão |
| NFR-08 | Manutenibilidade | testes independentes dos pesos; contratos versionados, adaptadores e migrations |
| NFR-09 | Operabilidade | pause/resume/cancel/retry, diagnóstico acionável e estimativa de disco |
| NFR-10 | Performance | medir por estágio e end-to-end; objetivo inicial RTF total ≤1 em conteúdo representativo, não garantia nem motivo para sacrificar qualidade |

## 3. Decisões arquiteturais (ADRs iniciais)

| ADR | Decisão | Justificativa / alternativa |
|---|---|---|
| 001 | Local-first e offline após provisionamento | Evita custo por minuto e envio de cursos; APIs comerciais apenas plugin futuro opt-in |
| 002 | Monólito modular Python; processo worker separado | Ecossistema IA, facilidade de testes; não usar microserviços distribuídos |
| 003 | SQLite local + filesystem de artefatos | Baixa manutenção; sem PostgreSQL/Redis; binários não armazenados como BLOB |
| 004 | Engines em processos isolados e ambientes dedicados quando necessário | Conflitos CUDA/PyTorch/Transformers, liberação de VRAM por encerramento real de processos |
| 005 | Inferência intercambiável por contratos e capabilities | Modelos novos sem alterar pipeline; seleção por benchmark e par de idiomas |
| 006 | Unidades de trabalho e checkpoints persistentes | Tolerância a falhas em longos vídeos, cache e regeneração seletiva |
| 007 | Timestamps inteiros em milissegundos no domínio; amostras inteiras para áudio final | Evitar deriva acumulada; a mídia original define a linha temporal |
| 008 | Tradução semântica e adaptação para fala distintas | Legendas fiéis, dublagem natural sem destruir conteúdo |
| 009 | Voz nativa de narrador como padrão | Melhor experiência de escuta e menor risco de direitos/consentimento |
| 010 | MKV multifaixas e sidecars; stream copy de vídeo quando viável | Preserva imagem, diminui custo de render; recodificação só explícita |
| 011 | CLI e prova de conceito antes de UI | Validar gargalos reais, evitar desenvolver tela para engine inviável |
| 012 | Web local FastAPI + React/TS + SSE | Reaproveitamento de API; Tauri só após validar distribuição |
| 013 | Modelos e binários grandes externos ao Git | Evitar repositório gigante; manifestos com versão/hash/licença e provisionamento explícito |
| 014 | Build vs integrate decidido em M0 | Avaliar pyVideoTrans, VideoLingo e SoniTranslate; não copiar código incompatível; caso solução pronta satisfaça requisitos, registrar e reconsiderar implementação própria |
| 015 | Separar revisão humana de sucesso técnico | Resultado pode ser tecnicamente exportável e exigir revisão; nunca ocultar omissões ou trechos problemáticos |
| 016 | Adaptação de fala por LLM local instrucionável, obrigatória no modo dublagem | Tradutor especializado (Hy-MT2) não aceita restrição de duração/sílabas; sem condensação, ZH→PT-BR estoura a janela na maioria das falas. Estimativa de duração antes do TTS evita loops de regeneração. Alternativa: só atempo/regeneração (rejeitada: acelera demais ou perde sincronia). Dispensável no modo legendas |
| 017 | Engines como subprocessos persistentes; agendamento orientado por estágio | Carregar modelo por task destrói o RTF (milhares de utterances por aula). Cada engine carrega uma vez, processa um lote de tasks e é encerrada antes da próxima engine GPU. Alternativa: processo por task (rejeitada por custo de load) ou todos os modelos residentes (não cabe em 8 GB) |
| 018 | Orquestração single-worker sem lease distribuído | Um único worker por workspace, garantido por lock de arquivo do SO; sem fencing token/lease no banco. Recuperação por reconciliação na inicialização. Durabilidade preservada por commit idempotente de artefatos por hash. Revisitar via ADR somente se houver múltiplos workers |
| 019 | Re-segmentação em sentenças antes da tradução; legendas geradas a partir das unidades traduzidas | Segmentos do ASR cortam frases e a pontuação em ZH é irregular; tradução precisa de frases completas e as cues precisam respeitar velocidade de leitura. Alternativa: traduzir segmento ASR 1:1 (rejeitada: perde contexto e gera legendas quebradas) |

As ADRs são decisões iniciais deste documento; criar arquivos individuais para desvios ou decisões substanciais, com contexto, alternativas, consequências e evidência. Não transformar todas as alterações de código em ADRs.

## 4. Arquitetura lógica

```mermaid
flowchart TD
  CLI[CLI] --> S[Application services]
  UI[React local UI] --> API[FastAPI loopback]
  API --> S
  S --> DB[(SQLite)]
  W[Worker scheduler] <--> DB
  W --> A[Artifact store / manifests]
  W --> E[Engine process supervisor]
  E --> M[FFmpeg / FFprobe]
  E --> R[ASR / alignment / VAD]
  E --> T[Translation / adaptation]
  E --> V[TTS]
  E --> X[Optional separation / QA]
  A --> F[Workspace / cache / exports]
  W --> EV[Persisted job events]
  EV --> DB
  API -->|SSE| UI
```

API/CLI são entradas finas para serviços de aplicação. Worker é o único responsável por executar tarefas. M1 pode rodar worker em primeiro plano pela CLI, mantendo estado persistente. A API não inicia uma engine diretamente em uma requisição HTTP. Toda tarefa que pode levar minutos é assíncrona e consultável por ID. O frontend não chama modelos diretamente. Não é necessário broker externo: worker único com polling curto do banco e backoff basta (§8.2).

### 4.1 Estrutura proposta de repositório

```text
babelith/
  CLAUDE.md
  README.md
  docs/
    SPEC.md
    adr/
    benchmarks/
    runbooks/
  pyproject.toml
  uv.lock
  .gitignore
  apps/
    api/
    cli/
    worker/
    web/                      # a partir de M7
  src/babelith/
    domain/                   # schemas, enums, invariants
    application/              # jobs, orchestration, services
    infrastructure/           # SQLite, artifacts, logs, processes
    pipeline/                 # DAG, dependencies, QA, policies
    engines/                  # protocols, registry, adapters
      media/
      asr/
      vad/
      alignment/
      translation/
      tts/
      separation/
    export/
  runtimes/                   # requirements/lock por engine quando necessário
  config/
    profiles/
    model_registry.yaml       # metadados, sem pesos
    glossaries/
  migrations/
  scripts/                    # doctor, bootstrap, benchmark
  tests/
    unit/
    integration/
    e2e/
    fixtures/                 # conteúdo pequeno, sintético ou autorizado
  workspace/                  # ignorado pelo git; fora do repo em produção
```

Escolha de layout ajustável em M1, mantendo fronteiras. Core usa Python typing, Pydantic para contratos e validação de fronteira, SQLAlchemy 2 + Alembic para schema SQLite (ou alternativa simples via ADR), pytest, Ruff e verificador estático (Pyright ou mypy). CLI sugerida Typer. React + TypeScript + Vite + Tailwind, gerenciador de pacotes com lockfile, Vitest/Playwright no momento da UI. Não tornar dependências de IA obrigatórias para instalar o core ou rodar unit tests.

## 5. Pipeline e unidades de trabalho

```mermaid
flowchart TD
  I[Import / probe] --> P[Prepare audio / time mapping]
  P --> C[Chunk plan / VAD]
  C --> ASR[ASR por bloco]
  ASR --> AL[Merge / align / normalize]
  AL --> SS[Re-segmentação em sentenças]
  SS --> G[Contexto e glossário]
  G --> TR[Tradução fiel por lote]
  TR --> SUB[Legendas originais / destino]
  TR --> AD[Adaptação de fala]
  AD --> TTS[TTS por utterance]
  TTS --> FIT[Fit / revisão / timeline]
  P -. opcional .-> SEP[Separação do fundo]
  SEP --> MIX[Mixagem]
  FIT --> MIX
  MIX --> QA[Validação de áudio]
  SUB --> EX[Export / mux]
  QA --> EX
  EX --> VERIFY[FFprobe + manifesto + QA final]
```

Não executar ramos simultaneamente na GPU padrão. Modo legendas interrompe o caminho após SUB; modo áudio avulso não exige mux de vídeo; modo vídeo completo depende dos ramos selecionados. O ASR é compartilhável entre destinos/vozes. Um job possui uma versão congelada de configuração e uma combinação de destino/voz. Reexportar ou editar gera nova revisão rastreável, não sobrescreve silenciosamente a saída anterior.

### 5.1 Importação e preparação

- Aceitar arquivos locais MP4, MKV, MOV, AVI, WEBM (outros se FFprobe/FFmpeg reconhecer); diretórios com extensão whitelist e preview. Sem downloads de sites. Não seguir links simbólicos/reparse points em varredura por padrão.
- FFprobe JSON: streams, codec, container, idioma, disposition, timestamps/timebase, duração, áudio disponível, start_time, resolução. Não usar somente extensão como evidência de formato. Selecionar faixa de fala, default primeira faixa default compatível; permitir override. Sem áudio: falha explícita `NO_AUDIO_STREAM`.
- SHA-256 streaming do conteúdo; tamanho/mtime para detectar alterações, não substitutos do hash. Caminhos canônicos, read-only na aplicação; bloquear input=output. Hash ou snapshot revalidado antes de etapas que voltam a ler a fonte.
- Criar áudio ASR PCM mono 16 kHz; preservar mapa do timestamp para a timeline original (incluindo offset de stream e PTS). Se necessário, gerar por bloco em vez de WAV gigantesco. Para mixagem final, usar PCM 48 kHz, estéreo ou layout suportado. Evitar processamento inteiro em RAM.
- Calcular orçamento de disco (modelos ausentes, intermediários PCM, export, margem). WAV mono 16 kHz 16-bit ≈115 MB/h; estéreo 48 kHz 16-bit ≈691 MB/h, sem overhead relevante. Estes números são fórmulas, não medições. Não copiar vídeo original por padrão. Falhar antes de processamento se espaço insuficiente; voltar após liberação.

### 5.2 Chunking, VAD e ASR

- Planejamento determinístico de blocos de cerca de 300 s, ajustando fronteiras próximas a silêncio (janela inicial ±15 s), sobreposição inicial 2 s quando necessário. Limites do adapter podem impor janelas menores. Cada chunk tem intervalo `core` não sobreposto e intervalo `read` com contexto; a cobertura core percorre a duração sem lacunas.
- **Chunk é unidade de checkpoint, não unidade de inferência.** O bloco de ~300 s define o que é salvo, retomado e invalidado. Dentro dele, o adapter decide a janela de inferência (ex.: Faster-Whisper `BatchedInferencePipeline` sobre segmentos de VAD, janelas internas de 30 s do Whisper). Não enviar 300 s contínuos a um modelo que não os suporte; não confundir os dois conceitos em código, config ou métricas.
- VAD (Silero via Faster-Whisper ou adapter) detecta fala, sem descartar permanentemente silêncios da timeline; usar padding e política para evitar cortes de fala baixa. Sem fala é resultado válido, não erro, e não sintetizar texto em silêncio.
- Transcrição sempre no idioma original, `task=transcribe`, não utilizar tradução do Whisper como destino arbitrário. Detectar idioma em amostras com fala ao longo do vídeo; salvar confidências disponíveis. Permitir override e emitir alerta para idioma incerto/misto. MVP não promete troca perfeita de idiomas por segmento.
- Adapter pode gerar word/character timestamps; alinhar quando suportado. Se timestamps precisos indisponíveis, marcar granularidade e não inventar alinhamento. Validar ordem e bounds.
- Deduplicação na sobreposição: atribuir pelo intervalo core/centro temporal com reconciliação de palavras e comparação textual apenas perto de fronteiras. Nunca deduplicar frases repetidas globalmente; sinalizar conflito para revisão. Normalização conservadora de pontuação, números e termos. Preservar transcrição bruta e normalizada.
- **Alucinação e loops** (falha típica do Whisper em aulas longas, provável parte do problema do sistema anterior — confirmar no M0 com o caso real): usar `condition_on_previous_text=False` por default para impedir propagação de loops entre janelas. Detectar por segmento: taxa de compressão alta (default inicial > 2.4), n-gramas repetidos consecutivamente, `avg_logprob` baixo, `no_speech_prob` alto com texto não vazio, texto em região que o VAD marcou como silêncio e frases-fantasma conhecidas por idioma ("obrigado por assistir", "请订阅", créditos de legendagem), mantidas como lista de dados versionada. Ação: re-tentar o segmento com fallback de temperatura; persistindo, descartar o texto da região silenciosa ou criar issue `ASR_SUSPECT_HALLUCINATION` com o trecho — nunca descartar fala detectada pelo VAD silenciosamente. Thresholds são defaults a medir, não valores validados.
- **Mandarim:** Whisper alterna entre caracteres simplificados e tradicionais e às vezes omite pontuação. Normalizar script conforme locale (`zh-CN` → simplificado, `zh-TW` → tradicional) via OpenCC no `text_normalized`, preservando `text_raw`. SHOULD usar prompt inicial curto com pontuação no script desejado quando o adapter suportar; medir efeito.
- Retry por OOM reduz batch, depois reinicia engine e tenta configuração menor conforme perfil; troca de modelo exige política explícita e proveniência; se não viável, tarefa bloqueada com diagnóstico.

### 5.3 Contexto, tradução e glossários

**Re-segmentação em sentenças (estágio próprio, ADR 019).** Segmentos do ASR são cortes de decodificação, não frases: quebram no meio da oração e, em mandarim, a pontuação é irregular. Antes de traduzir, um estágio determinístico `segment_sentences` produz `SentenceUnit`s a partir dos segmentos normalizados: (1) quebrar em pontuação final (`. ? !` e `。？！`); (2) quando não houver pontuação, quebrar em pausas do VAD ≥ limiar (default inicial 700 ms) ou em palavra com timestamp; (3) unir fragmentos curtos (< 1 s ou < 3 palavras/6 caracteres CJK) ao vizinho mais próximo no tempo; (4) impor duração máxima (default inicial 15 s), quebrando na maior pausa interna. Cada `SentenceUnit` referencia os segmentos e, quando há word timestamps, as palavras de origem; texto concatenado deve reproduzir exatamente o texto normalizado (sem perda, sem duplicação) — invariante testada. MAY usar o LLM local para restaurar pontuação em ZH sem pontuação, como sub-etapa opcional validada (mesmos caracteres de entrada e saída, exceto pontuação). As unidades de tradução abaixo são formadas a partir dessas sentenças.

Manter texto fiel separado do texto de dublagem. Agrupar frases consecutivas em unidades semânticas, conservar IDs dos segmentos ASR e intervalo, sem duplicar ou descartar conteúdo. Usar lotes limitados pelo token budget do modelo, com contexto anterior/posterior somente leitura e resumo do curso opcional. Um tradutor especializado que não suporte contexto estruturado deve receber entrada no formato recomendado e ter outputs mapeados por unidade; não presumir suporte JSON ou prompts arbitrários. Quando LLM geral fizer revisão, saída estruturada validada; não permitir que texto da aula seja interpretado como instrução do sistema. Validar IDs, contagem, idioma, entidades, números, negação e glossário. Falha de estrutura: retry limitado, lote menor, depois item individual ou revisão. Nunca inventar tradução ausente.

Exemplo de glossário versionado (UTF-8 YAML):

```yaml
id: digital-painting-en-zh-ptbr
version: 1
locale: pt-BR
entries:
  - source: gesture drawing
    source_locale: en
    preferred: desenho gestual
    notes: estudo de movimento e ritmo
  - source: value grouping
    source_locale: en
    preferred: agrupamento de valores tonais
  - source: 明暗交界线
    source_locale: zh-CN
    preferred: limite entre luz e sombra
  - source: 色温
    source_locale: zh-CN
    preferred: temperatura de cor
```

Glossários são dados editáveis, não prompts executáveis. Perfil geral além dos específicos de arte. Armazenar hash e versão do glossário, regras e prompts. Não forçar substituição cega que quebre sentido contextual. Por padrão, preservar termos de software quando consagrados no idioma-alvo; PT-BR deve ser validado por falante nativo, especialmente sotaque, termos e leitura de números. Suporte a idioma do produto é a interseção das capabilities dos engines escolhidos; mostrar limitações, distinguir `zh-CN`, `zh-TW`, cantonês (`yue`) e códigos internos de providers; usar BCP-47 no domínio.

### 5.4 Legendas

**Geração de cues a partir das unidades traduzidas (ADR 019).** Uma unidade traduzida pode cobrir vários segmentos de origem, então as cues de destino não são mapeadas 1:1 aos segmentos ASR. Para cada unidade: (1) dividir `translated_text` em cues respeitando limites de linha, caracteres/s e duração; preferir pontos de quebra em pontuação e conectivos; (2) distribuir o tempo da unidade entre as cues proporcionalmente ao número de caracteres, ancorando os limites, quando houver word timestamps, à palavra de origem mais próxima correspondente e, sem eles, a pausas do VAD internas à unidade; (3) nunca ultrapassar os limites `[start_ms, end_ms)` da unidade nem sobrepor a cue seguinte; (4) se a unidade for curta demais para legibilidade, estender até o início da próxima fala/cue (máx. default 1 s) ou emitir warning. Legenda original segue o mesmo procedimento sobre as `SentenceUnit`s. Ancoragem semântica fina (alinhamento palavra-a-palavra entre idiomas) é melhoria de M8, não requisito.

Gerar SRT original, SRT traduzido e, opcionalmente, SRT bilíngue (duas linhas quando legível, ou aviso se exceder). VTT para player web; ASS opcional. Timestamps absolutos do vídeo, UTF-8, ordem crescente, sem intervalos inválidos; quebras de linha no limite de palavras/grafemas, sem partir caracteres CJK. Defaults iniciais: 2 linhas, 42 caracteres/linha para PT-BR, alerta acima de 17 caracteres/s e duração alvo 1–7 s, configuráveis por idioma. Limites de legibilidade geram alerta e podem exigir redistribuição de cues; não truncar conteúdo para obedecer limite. Manter fidelidade das legendas, que podem diferir da fala adaptada.

### 5.5 Adaptação e síntese de voz

- Agrupar utterances naturais de frases curtas, não sintetizar 5 minutos em uma chamada. Vincular cada utterance aos IDs de tradução e intervalo absoluto; preservar ordem e consistência de speaker/voice profile. Tempo alvo considera pausas livres até fala seguinte, não invade janela bloqueada por outra fala.
- **Início ancorado no VAD.** Timestamps de segmento do ASR podem errar centenas de ms, e word timestamps em mandarim são pouco confiáveis. O `start_ms` da utterance MUST ser ajustado ao início de fala detectado pelo VAD mais próximo (busca default ±300 ms); forced alignment, quando disponível e validado, tem precedência. Registrar a origem do ajuste.
- **Janela elástica.** Além do silêncio posterior, a utterance MAY antecipar o início para dentro do silêncio anterior livre (default máx. 300 ms, sem invadir a utterance anterior), pois falas dubladas ligeiramente adiantadas soam naturais e preservam sincronia com a ação na tela; atrasar o início não é permitido por padrão. O `budget_ms` (§5.5.1) inclui essa margem.
- Perfil padrão: narrador nativo PT-BR fixo, voz sintética/padrão ou referência cuja licença/autorização permita. Verificar disponibilidade concreta no adapter. Não afirmar que todo TTS multilíngue possui preset brasileiro. Para modelos que exigem referência, provisionar voz autorizada explicitamente; não extrair automaticamente voz do professor. Guardar fingerprint da referência, parâmetros, seed quando suportado, transcrição de referência se necessária; seed não garante determinismo bit a bit.
- Criar `dub_text` adaptado sem cortar explicação, números, relações ou instruções; manter `translated_text` original. O texto de dublagem é auditável e editável. Para PT-BR, normalização de números, unidades, siglas e pontuação dependente de idioma e contexto. A geração do `dub_text` segue §5.5.1.
- TTS retorna WAV e metadados reais: duração, sample rate, engine/model revision, parâmetros efetivos e avisos. Se capability `duration_control` existir, fornecer duração alvo; se não existir, omitir e medir. Checar áudio vazio, clipping, silêncio excessivo e duração. Até duas novas tentativas configuráveis para ajuste de texto/voz. Reprocessar somente os itens afetados.
- Política de fit: (1) janela de fala original + silêncio disponível; (2) adaptação semântica concisa **antes** da síntese, guiada pela duração estimada (§5.5.1); (3) geração com duração/velocidade quando suportado; (4) ajuste moderado de tempo sem alterar pitch (FFmpeg atempo, razão inicial 0.90–1.15, configurável), medir após ajuste; (5) se ainda fora da janela, nova adaptação com orçamento reduzido pela diferença medida, contando em `max_fit_regenerations`; (6) alerta bloqueante se continuar fora da janela. Nunca acelerar ilimitadamente, apagar fala ou sobrepor silenciosamente. Se usuário aprovar exceção, persistir justificativa.
- Padrão de consistência: mesma voice profile em todos os blocos do vídeo e curso, salvo override; não redesenhar timbre por frase. TTS zero-shot tende a variar timbre e prosódia entre falas ao longo de horas: fixar referência, parâmetros e seed por voice profile; normalizar loudness por utterance (alvo intermediário configurável) antes da mixagem; QA detecta outliers de pitch médio, energia e velocidade em relação à distribuição do job e os regenera uma vez antes de virar warning. Diarização e múltiplas vozes são opcionais, não inferir identidades reais. Vozes simultâneas são caso explícito de revisão até suporte validado.

### 5.5.1 Adaptação de fala (`dub_text`)

**Problema.** A tradução fiel frequentemente não cabe no tempo da fala original: mandarim é denso e o português falado tende a ser mais longo (hipótese a medir no M0, não fato). Exemplo: 「先看大形，再画细节。」 dura 2,8 s; a tradução fiel "Observe primeiro as formas principais e depois desenhe os detalhes." leva ~4,2 s falada; a adaptação "Primeiro as formas grandes, depois os detalhes." leva ~2,7 s com o mesmo sentido pedagógico. Acelerar 1,5×, invadir a fala seguinte ou cortar o final são inaceitáveis; a adaptação reescreve o texto para caber.

**Quem executa.** Tradutor especializado (Hy-MT2) recebe frase e devolve tradução; não aceita instruções de duração, sílabas ou preservação. A adaptação MUST usar um LLM local instrucionável (`AdaptationEngine`), rodando via llama.cpp/Ollama loopback/Transformers, candidato inicial de 7–8B quantizado (~5 GB em Q4, a medir). Não compartilha VRAM com o TTS: todas as adaptações pendentes do job (ou da fila) executam em uma sessão do LLM, o processo é encerrado e só então o TTS inicia.

```text
ASR ──► Hy-MT2 ──► translated_text ──► legenda (fiel)
                        │
                        ▼
              estimativa de duração ── cabe? ──► dub_text = translated_text (passthrough)
                        │ não
                        ▼
              LLM local (original + tradução + orçamento + glossário)
                        │
                        ▼
              validação ──► dub_text ──► TTS ──► medição ──► fit (§5.5)
```

**Orçamento e estimativa.**

- `budget_ms` = janela da utterance (início ancorado no VAD até a próxima fala bloqueada, incluindo silêncio livre posterior e a antecipação permitida no silêncio anterior, §5.5) multiplicada por margem de segurança (default 0.95).
- `estimated_ms = syllables(dub_text_normalizado) / rate × 1000`. Contar sílabas **após** normalização para fala (números, unidades e siglas expandidos: "1/4" → "um quarto"), por heurística de núcleos vocálicos PT-BR; precisão da heurística testada em unit tests e medida contra áudio real.
- `rate` (sílabas/s) é propriedade calibrada da `VoiceProfile` + parâmetros de velocidade: no M4, sintetizar um conjunto de calibração e registrar média e dispersão. Default provisório 5.5 sílabas/s apenas até calibração; não é medição.
- Se `estimated_ms ≤ budget_ms`: `adaptation_status = passthrough`, sem chamada ao LLM. Espera-se passthrough frequente em EN→PT-BR e adaptação frequente em ZH→PT-BR (hipótese a medir).
- Caso contrário: chamar o LLM com meta `target_syllables = floor(budget_ms × rate / 1000)`.

**Contrato da chamada.**

- Entrada por item: `utterance_id`, texto original, `translated_text`, `target_syllables`, termos do glossário presentes na unidade, contexto anterior/posterior somente leitura. Lotes de vários itens permitidos com mapeamento por ID.
- Prompt de sistema fixo e versionado (hash no fingerprint); texto da aula sempre em campos delimitados como dado, nunca como instrução (§5.3). Temperatura baixa; seed registrada quando suportado.
- Saída estruturada validada (`{id, dub_text}` por item); IDs ausentes, extras ou duplicados = falha de estrutura.

**Regras de conteúdo (incluídas no prompt e verificadas na validação).**

| Pode remover/condensar | Nunca remover ou alterar |
|---|---|
| hesitações, repetições, marcadores conversacionais ("então", "né", "ok"), redundâncias, reformulações | números, unidades, medidas, negações, termos do glossário, nomes de ferramentas/atalhos, relações causais e sequenciais ("primeiro… depois", "porque"), instruções e advertências |

**Validação (determinística, após cada resposta).**

1. Conjunto de números/unidades normalizados de `dub_text` igual ao de `translated_text`.
2. Negações presentes na tradução (não, nunca, nem, sem, nenhum…) presentes no `dub_text`.
3. Termos `preferred` do glossário que constam na tradução constam no `dub_text`.
4. Nenhum número, entidade ou termo do glossário novo que não esteja na tradução.
5. Idioma PT-BR; texto não vazio; `estimated_ms ≤ budget_ms × tolerância` (default 1.05).

Falha: retry limitado (default 2) com o motivo da falha informado ao LLM; persistindo, `dub_text = translated_text`, `adaptation_status = failed_validation` e issue `ADAPTATION_FAILED` (o fit pós-TTS decide se vira blocker). Nunca cortar texto para forçar caber. A validação automática é indicativa (§5.7); trechos com compressão alta (ex.: `syllables(dub)/syllables(translated) < 0.6`) geram warning para revisão humana.

**Edição e cache.** `dub_text` editado manualmente recebe `adaptation_status = manual` e nunca é sobrescrito por reprocessamento automático sem reset explícito. Fingerprint da tarefa de adaptação inclui hash de `translated_text`, `budget_ms`, `rate` da voice profile, modelo/revisão, versão do prompt e hash do glossário. Trocar de voz com `rate` diferente invalida adaptação e TTS (§8.3).

**Disponibilidade.** Modo legendas não executa adaptação. Se nenhum LLM de adaptação estiver instalado, o modo dublagem MAY rodar em `adaptation: disabled` apenas com aceite explícito do usuário, registrado no job, sabendo que haverá mais atempo e issues de fit. Nunca recorrer a provider remoto.

**Métricas (por job e no benchmark).** % passthrough / adaptado / falha de validação / manual; distribuição da razão de compressão em sílabas; erro entre `estimated_ms` e duração TTS medida; quantas utterances ainda precisaram de atempo ou nova adaptação após a primeira síntese.

### 5.6 Timeline, mixagem e exportação

Usar timeline de vídeo como origem e calcular posicionamento em amostras a partir de timestamps absolutos, não concatenar clips sequencialmente com arredondamento cumulativo. `sample_index = round(ms * sample_rate / 1000)` com regra determinística. Garantir silêncio nas lacunas, duração final igual à duração de referência dentro da tolerância de codec/container; evitar padding/corte de fala para forçar duração. Escrever por janelas ou streaming, sem construir array de 3 h na RAM. Conferir PTS, VFR, áudio offset e encoder delay em fixtures; não assumir FPS constante.

Modos: `dub_only` (padrão, sem voz original na faixa dublada), `voiceover_ducked` (opcional, original audível e atenuado sob narração) e `separated_background` (opcional após benchmark de Demucs ou alternativa; sem promessa de remover voz perfeitamente). Preservar faixa original separada. Se separação produzir vazamento, marcar aviso; não aplicar automaticamente se usuário escolheu dub_only. Normalização por loudness com alvo inicial -16 LUFS estéreo e true peak ≤ -1 dBTP, configurável, preferir análise em duas passagens e evitar mudanças abruptas de volume. Testar mixagem com silêncio longo e limites de clipping.

Exportação com FFmpeg usando lista explícita de streams (`-map`), metadata de idioma/nome/disposition, não shell interpolation. MKV padrão: vídeo original stream-copy se suportado, áudio original preservado por cópia se possível, dublagem AAC ou FLAC conforme perfil, legendas SRT muxadas quando compatíveis. Preservar demais streams/chapters suportados conforme configuração; avisar sobre descartes. MP4 opcional, limitações de legendas/codecs exibidas. Recodificar vídeo apenas com aceite explícito; não alterar original. Para sidecars exportar WAV/FLAC/AAC e SRT/VTT, manifesto JSON com correspondência e SHA-256. Escrever em arquivo temporário no mesmo volume, validar FFprobe e rename atômico; sem `-y` em caminho final existente. Versões anteriores preservadas até limpeza explícita. Sem burn-in de legenda por padrão.

### 5.7 QA e revisão

Validação obrigatória: artefatos presentes e verificáveis; todos segmentos com resultados ou marcações explícitas; timestamps em bounds; ausência de truncamento silencioso; cobertura de fala; áudio decodificável; clipping e duração; streams selecionados; manifesto completo. Opcional: retranscrever áudio dublado e comparar com `dub_text` (CER/WER ou alinhamento, sem tratar ASR como oráculo); comparar números, glossário e similaridade semântica. A revisão automática é indicativa, não certificação de fidelidade. `blocker` impede conclusão/export padrão; `warning` permite resultado `completed_with_warnings`; usuário pode corrigir ou aceitar exceção registrada. Estado técnico e status de revisão separados. Prévia de segmento antes de exportação; revisão de trechos de risco.

## 6. Engines e seleção dos modelos

### 6.1 Registro e estratégia de escolha

A lista abaixo define **candidatos**, não resultados confirmados. M0 verifica versões, licenças do código e dos pesos, instalação, consumo e qualidade no hardware de referência. Só promover a `validated` modelos com smoke test e resultados registrados; o sistema deve consultar capabilities, não inferi-las pelo nome.

| Função | Candidato prioritário | Alternativas / uso |
|---|---|---|
| Mídia | FFmpeg + FFprobe | ferramentas obrigatórias; versão e configuração de build registradas |
| ASR | Faster-Whisper Large-v3, CUDA `int8_float16` | Large-v3 Turbo para velocidade, Qwen3-ASR 0.6B/1.7B para comparação especialmente CJK, CPU/int8 como fallback explícito |
| VAD | Silero (integrado ou adapter) | política configurável |
| Alinhamento | timestamps Faster-Whisper | WhisperX ou Qwen3-ForcedAligner 0.6B quando suportados; não obrigatório no início |
| Tradução | Hy-MT2 1.8B | Hy-MT2 7B quantizado se compatível; Qwen local via Ollama/llama.cpp/Transformers para tradução ou revisão contextual |
| Adaptação de fala | LLM local instrucionável 7–8B quantizado (ex.: família Qwen3 via llama.cpp/Ollama loopback) | modelo menor (3–4B) se VRAM/RTF exigirem; comparar fidelidade das regras de §5.5.1; mesmo modelo pode servir à revisão contextual da tradução |
| TTS | OmniVoice | Qwen3-TTS 0.6B/1.7B; VoxCPM2; Chatterbox Multilingual e CosyVoice 3 como alternativas de investigação |
| TTS leve | Piper ou alternativa validada para PT-BR | fallback explícito para CPU; qualidade e licença da voz precisam de verificação |
| Separação | Demucs | opcional; investigar alternativa mantida se necessário |
| Diarização | adapter WhisperX/pyannote ou alternativa | opcional; modelos gated exigem provisionamento autorizado, sem dependência no MVP |

Faster-Whisper é CTranslate2 e não deve compartilhar ambiente com todas as engines PyTorch por padrão. Qwen3-ASR declara 52 idiomas/dialetos e o ForcedAligner cobre um conjunto menor, incluindo PT; isso não valida qualidade em cada sotaque. Hy-MT2 tem variantes 1.8B/7B documentadas; não presumir que um GGUF específico ou versão Ollama exista ou seja compatível. OmniVoice declara controle de duração/velocidade e clonagem, a validar na revisão fixada. Qwen3-TTS declara suporte a português, mas a voz PT-BR e a naturalidade precisam de teste. VoxCPM2 é candidato secundário, não integrar antes de validar necessidade.

### 6.2 Perfis iniciais

| Perfil | ASR | Tradução | Adaptação de fala | Voz | Política |
|---|---|---|---|---|---|
| rápido | Faster-Whisper Turbo | Hy-MT2 1.8B | LLM menor aprovado (3–4B) | engine leve aprovada | validação estrutural obrigatória, QA semântico opcional |
| balanceado (default pretendido) | Large-v3 int8_float16 | Hy-MT2 1.8B + glossário; revisão opcional | LLM 7–8B quantizado aprovado | OmniVoice com voz aprovada | QA de cobertura, fit, termos; alinhamento conforme suporte |
| qualidade | vencedor por idioma entre Large-v3/Qwen3-ASR | Hy-MT2 7B quantizado ou melhor candidato, revisão contextual | vencedor do benchmark de adaptação | vencedor entre OmniVoice/Qwen3-TTS/VoxCPM2 | alinhamento quando possível, retranscrição opcional e revisão de risco |

A coluna de adaptação só se aplica a modos com dublagem (§5.5.1).

Não habilitar perfil sem engines disponíveis. Se qualidade exceder VRAM, oferecer alternativa compatível com redução de batch ou offload/CPU documentado; jamais baixar outro modelo ou enviar dados à nuvem sem autorização. RTF e qualidade são medidos separadamente. A configuração efetiva deve ser salva; se o usuário desejar repetir com outro modelo, criar revisão.

### 6.3 Contratos dos adapters

Exemplo conceitual de protocolos tipados; M1 fixa schemas Pydantic e versão. `PathRef` é ID/relativo a diretório de trabalho permitido, não URL. As funções recebem apenas dados necessários, sem acesso direto ao banco. Não enviar WAV gigante por JSON/base64; áudio trafega por caminho de arquivo e o adapter usa o caminho de saída atribuído.

**Runtime de engine (ADR 017).** Cada engine roda como subprocesso **persistente** no seu ambiente: inicia, carrega o modelo uma vez, responde `ready` com metadados (versão, device, VRAM usada), processa N requests e encerra sob comando `shutdown` ou ao fim do lote do estágio. Protocolo: JSONL versionado, uma mensagem por linha, campos `protocol_version`, `request_id`, `type` (`load`, `request`, `result`, `progress`, `error`, `heartbeat`, `shutdown`). Requisitos:

- **Isolamento do canal.** Bibliotecas de IA escrevem em stdout (prints, barras tqdm, avisos) e corrompem JSONL. O bootstrap do runtime MUST, antes de importar qualquer biblioteca de IA, duplicar o descritor original de stdout para uso exclusivo do protocolo e redirecionar `sys.stdout` e o fd 1 para stderr; stderr vai para log rotativo. Linha não-JSON no canal é erro de protocolo testado.
- **Heartbeat e progresso** emitidos pelo runtime em thread própria; o supervisor diferencia "vivo e progredindo", "vivo sem progresso além do timeout" e "morto".
- **Encerramento confiável no Windows.** O supervisor cria cada runtime dentro de um **Job Object** com `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` (pywin32 ou ctypes), de modo que cancelamento, crash do worker ou kill do processo pai encerrem toda a árvore (inclusive netos criados por bibliotecas) e liberem a VRAM. `terminate()` sozinho não basta. No Linux, grupo de processos + `SIGTERM`/`SIGKILL`. Testado com processo-neto fake que ignora sinais.
- **Confirmação de liberação de VRAM** após encerramento (consulta NVML/nvidia-smi) antes de iniciar a próxima engine GPU; se não liberar dentro do timeout, bloquear com diagnóstico.
- Adapters fake implementam o mesmo protocolo, permitindo testar supervisor, cancelamento e falhas sem GPU.

```python
from typing import Protocol

class MediaEngine(Protocol):
    def probe(self, request: ProbeRequest) -> ProbeResult: ...
    def extract(self, request: ExtractRequest) -> ArtifactResult: ...
    def mux(self, request: MuxRequest) -> ArtifactResult: ...

class ASREngine(Protocol):
    def transcribe(self, request: ASRRequest) -> ASRResult: ...

class AlignmentEngine(Protocol):
    def align(self, request: AlignRequest) -> AlignResult: ...

class TranslationEngine(Protocol):
    def translate(self, request: TranslationRequest) -> TranslationResult: ...

class AdaptationEngine(Protocol):
    def adapt(self, request: AdaptationRequest) -> AdaptationResult: ...

class TTSEngine(Protocol):
    def synthesize(self, request: TTSRequest) -> TTSResult: ...

class SeparationEngine(Protocol):
    def separate(self, request: SeparationRequest) -> SeparationResult: ...
```

Comum: `engine_id`, `engine_version`, `model_id`, `model_revision`, `schema_version`, `device`, `dtype`, `quantization`, `languages`, `capabilities`, `max_input`, `local_only`, `license_status`, `health()`. `ASRRequest` contém áudio, janela e locale; resposta contém segmentos/tokens e granularidade. Tradução recebe unidades, contexto, locale e glossário; retorna mapa por ID. TTS recebe texto, locale, voice ID, target_ms opcional, parâmetros e path de saída; retorna artefato e duração medida. Erros tipados: `UNSUPPORTED_LANGUAGE`, `MODEL_NOT_INSTALLED`, `ENGINE_INCOMPATIBLE`, `INVALID_INPUT`, `OOM`, `TIMEOUT`, `INVALID_OUTPUT`, `DISK_FULL`, `CANCELLED`, `UNKNOWN`. Nada de fallback implícito a serviços pagos.

### 6.4 Provisionamento e segurança de dependências

Manifesto registra origem oficial, revisão/commit ou SHA de release, checksum quando publicado/calculado, tamanho, licenças de código e pesos (incluindo vozes), versão do runtime, plataformas, status `candidate|validated|blocked|deprecated`. Aceitar download apenas por comando explícito `models install`, mostrar espaço e origem, validar hashes antes de uso; desabilitar execução de código remoto arbitrário, preferir formatos de pesos seguros, revisar exceções `trust_remote_code` individualmente. Não incluir pesos ou mídia no Git. Fixar locks por runtime; upgrades só após smoke/regression. Downloads não fazem parte de `jobs run`. Offline: `local_files_only` e modo offline onde aplicável; Ollama limitado a loopback com modelo provisionado; nenhum cloud model. CI não baixa pesos grandes automaticamente.

## 7. Persistência e contratos de domínio

### 7.1 Entidades

IDs UUID (prefixos legíveis opcionais), datas UTC ISO-8601, `schema_version` em manifests, idiomas BCP-47, timestamps int64 em ms e intervalos semiabertos `[start_ms, end_ms)`. Hash de artefato SHA-256. Não armazenar bytes no SQLite. Índices e constraints de FK/unique; foreign_keys ON em cada conexão, WAL no disco local, busy timeout, transações curtas, migrations testadas. Não suportar banco em SMB/sincronizador de arquivos no MVP.

| Entidade | Campos principais |
|---|---|
| Course | id, title, source_root, glossary_id?, created_at |
| MediaAsset | id, course_id?, canonical_path, sha256, size, mtime, probe_json, duration_ms, audio_stream_index, created_at |
| Job | id, media_id, mode, source_locale/auto, target_locale, profile_snapshot_json, config_hash, revision, parent_job_id?, state, desired_state, timestamps, progress, last_error |
| Chunk | id, job_id, ordinal, core_start/end_ms, read_start/end_ms, plan_hash |
| Task | id, job_id, stage, engine_id, unit_key, fingerprint, state, attempt_count, max_attempts, priority, available_at, last_error_code, timestamps |
| SentenceUnit | id, transcript_revision_id, ordinal, source_segment_ids, start_ms, end_ms, text, split_reason (`punctuation`/`pause`/`max_duration`/`llm_punctuation`) |
| TaskDependency | task_id, depends_on_task_id (unique pair; DAG acíclico) |
| TaskAttempt | id, task_id, attempt_no, worker_session_id, config_effective, started_at, ended_at, status, error_code, log_ref, metrics_json |
| Artifact | id, type, sha256, relative_path, size, schema_version, metadata_json, created_at, integrity_status |
| TaskOutput | task_id, role, artifact_id (unique task/role/index quando múltiplos) |
| SourceSegment | id, transcript_revision_id, chunk_id, ordinal, start_ms, end_ms, text_raw, text_normalized, locale, speaker_id?, confidence?, timing_granularity, flags |
| TranslationUnit | id, translation_revision_id, ordinal, source_segment_ids, start_ms, end_ms, translated_text, locale, glossary_hash, review_status |
| Utterance | id, dub_revision_id, translation_unit_ids, speaker_id?, voice_profile_id, start_ms, target_end_ms, budget_ms, dub_text, adaptation_status (`passthrough`/`adapted`/`failed_validation`/`manual`/`disabled`), estimated_duration_ms, spoken_duration_ms?, fit_status, audio_artifact_id? |
| VoiceProfile | id, label, locale, engine_id, preset/reference_artifact_id?, reference_hash?, consent/license_note, settings_json, speech_rate_sps?, speech_rate_calibration_artifact_id?, revision |
| Glossary | id, name, locale, revision, content_hash, entries_json |
| ReviewIssue | id, job_id, unit_key, code, severity, message, status, resolution, timestamps |
| Export | id, job_id, config_hash, artifact_id, manifest_artifact_id, format, created_at |
| JobEvent | id crescente, job_id, task_id?, event_type, payload_redacted_json, created_at |

`TranscriptRevision`, `TranslationRevision`, `DubRevision` são versões imutáveis (id, parent_id?, provenance, created_at), referenciadas pelo job; podem ser implementadas como tabelas ou registros de artefato com constraints equivalentes, definido em M1. **Opção recomendada (mais simples):** a saída de cada engine é um artefato JSON imutável (a "revisão base"), e as edições do usuário ficam numa tabela `UnitEdit` (unit_kind, unit_id, field, value, base_revision, edit_revision, created_at) aplicada como overlay; a revisão efetiva = base + edits até `edit_revision`. Mesmo efeito (histórico, nova revisão por edição, base nunca alterada) com menos tabelas; as linhas de `SourceSegment`/`TranslationUnit`/`Utterance` servem como índice consultável do artefato base. Relações de lista podem usar tabelas de associação; JSON somente onde não prejudicar integridade e query. Não duplicar payload pesado desnecessariamente. `source_segment_ids` e `translation_unit_ids` sempre apontam a versão válida; edits geram revisão e preservam origem. Não editar resultados de engine in-place.

### 7.2 Exemplo de documento intermediário

```json
{
  "schema_version": 1,
  "media_id": "media_example",
  "timeline": {"duration_ms": 10800000, "origin": "normalized_media_pts"},
  "source_locale": "zh-CN",
  "target_locale": "pt-BR",
  "segments": [
    {
      "id": "seg_example",
      "start_ms": 12000,
      "end_ms": 16100,
      "text_raw": "先看大形，再画细节。",
      "text_normalized": "先看大形，再画细节。",
      "timing_granularity": "segment"
    }
  ],
  "translations": [
    {
      "id": "tr_example",
      "source_segment_ids": ["seg_example"],
      "translated_text": "Observe primeiro as formas principais e depois desenhe os detalhes."
    }
  ],
  "utterances": [
    {
      "id": "utt_example",
      "translation_unit_ids": ["tr_example"],
      "start_ms": 12000,
      "target_end_ms": 17000,
      "dub_text": "Veja primeiro as formas principais, depois os detalhes.",
      "voice_profile_id": "voice_example",
      "fit_status": "pending"
    }
  ]
}
```

IDs ilustrativos; implementação não deve interpretar este exemplo como formato final de todos os arquivos. Schemas distinguem confidence ausente de zero, resultados vazios válidos de falha, e locale desconhecido de detectado. Pydantic com campos extras proibidos nos contratos versionados; evolução via schema_version/migration.

## 8. Orquestração, checkpoints e cache

### 8.1 Estados

Job: `queued`, `running`, `pausing`, `paused`, `cancelling`, `cancelled`, `failed`, `needs_review`, `completed`, `completed_with_warnings`. Task: `pending`, `ready`, `running`, `retry_wait`, `succeeded`, `failed`, `blocked`, `cancelled`. `desired_state` controla intenção do usuário; worker é autoridade sobre estado efetivo. Não marcar job completo enquanto tarefa obrigatória pendente ou bloqueante. Pausar impede o início de novas tasks; tarefa ativa conclui a unidade atual ou é interrompida por política, sem commit parcial. Resume de paused/cancelled inicia somente tarefas restantes após confirmação; retry de failed mantém histórico. Alteração de parâmetros de conteúdo cria nova revisão; retry técnico não altera semântica sem política explícita.

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> running
  running --> pausing
  pausing --> paused
  paused --> queued
  running --> cancelling
  queued --> cancelling
  paused --> cancelling
  cancelling --> cancelled
  cancelled --> queued: resume explícito
  running --> failed
  failed --> queued: retry explícito
  running --> needs_review
  needs_review --> queued: correção ou resolução
  running --> completed
  running --> completed_with_warnings
```

A criação de job é idempotente com chave fornecida pelo cliente; colisão com payload diferente → 409. Não confundir deduplicação de trabalho com impedir o usuário de criar nova revisão. Tarefas são identificadas por job/stage/unit/fingerprint. Dependências explícitas; se upstream falhar, bloquear apenas downstream dependente, manter tarefas independentes possíveis. **Agendamento orientado por estágio (ADR 017).** O scheduler escolhe primeiro **qual engine** carregar, depois quais tasks enviar a ela: seleciona a engine com tasks `ready` de maior prioridade (FIFO por job com prioridade ajustável), inicia o runtime, envia todas as tasks `ready` daquela engine em lotes até esgotar ou atingir um limite de lote (default: tempo máximo de ocupação, ex. 30 min, para evitar starvation de jobs prioritários), encerra o runtime e repete. Na prática uma aula passa por ASR completo → tradução → adaptação → TTS, cada um com um único load de modelo. Tasks CPU-only (FFmpeg, segmentação, legendas, mix) podem rodar em paralelo às GPU, limitadas por configuração. Exclusão da GPU é garantida pelo supervisor (uma engine GPU viva por vez), não por estado no banco.

### 8.2 Execução, commit de resultado e recuperação (ADR 018)

Há **um único worker por workspace**. Não há lease distribuído, fencing token nem heartbeat no banco: com um só executor eles protegem contra concorrência inexistente e adicionam estados difíceis de testar.

1. **Exclusividade.** Ao iniciar, o worker adquire lock exclusivo de arquivo do SO em `workspace/worker.lock` (`msvcrt.locking`/`LockFileEx` no Windows, `fcntl.flock` no Linux), gravando PID e `worker_session_id`. Segunda instância falha imediatamente com mensagem acionável. O lock é liberado pelo SO se o processo morrer, sem depender de limpeza.
2. **Início de task.** Em transação curta: verificar `desired_state`, dependências, `available_at`, disco; marcar task `running`, criar `TaskAttempt` com `worker_session_id`. Nenhum lock de banco é mantido durante inferência.
3. **Execução** fora da transação, em diretório temporário único por tentativa (`tmp/<job>/<task>/<attempt>/`). Watchdog do supervisor (§6.3) é a única supervisão de tempo.
4. **Promoção.** Validar output, calcular SHA-256, fazer flush/fsync e promover ao caminho imutável por hash via rename atômico no mesmo volume. Arquivo parcial nunca é aceito.
5. **Commit.** Em uma única transação: confirmar que a task ainda está `running` na mesma tentativa e que `desired_state` não é cancelamento (cancelamento invalida o commit), registrar outputs, sucesso e evento. Commit é idempotente: reaplicar o mesmo artefato (mesmo hash) à mesma task/role é no-op. Falha entre rename e commit deixa artefato órfão seguro, nunca referência inválida.
6. **Recuperação na inicialização.** Após adquirir o lock: (a) encerrar runtimes órfãos de sessões anteriores (registrados por PID + horário de criação para evitar matar PID reutilizado) e confirmar liberação de VRAM; (b) marcar toda task `running` de sessão anterior como tentativa `interrupted` e devolvê-la a `ready` (sem consumir tentativa por falha técnica do worker, com limite anti-loop); (c) verificar hashes dos artefatos referenciados por tasks recentes e, por amostragem configurável, dos demais; corrupção invalida o cache e os dependentes, com explicação; (d) órfãos ficam para o GC após janela de segurança.

Não existe atomicidade real entre filesystem e SQLite; a reconciliação acima é o mecanismo. Sem promessa de exactly-once de execução; garantir idempotência de commit e reutilização de outputs válidos. Se no futuro houver múltiplos workers (ex.: um CPU e um GPU), reintroduzir claim com lease via nova ADR.

Retries: transitório 3 tentativas totais por default, backoff exponencial com jitter (ex.: 5/15 s), máximo configurável. OOM reduz batch dentro de limites e descarrega processo; depois falha acionável. `DISK_FULL`, licença ausente, modelo indisponível, entrada inválida e idioma não suportado bloqueiam sem retry cego. Timeout configurável por engine/chunk; watchdog diferencia progresso lento de processo travado. Cancelamento encerra filhos e arquivos temporários; checkpoints concluídos permanecem. Testar restart Windows e caminhos Unicode.

### 8.3 Cache e invalidação

Fingerprint de cada tarefa = SHA-256 de JSON canônico com versão do schema/algoritmo, hashes dos inputs imediatos, parâmetros semânticos efetivos, versões/revisões de engines/modelos, prompt/template e glossário quando aplicáveis. Não usar timestamps de execução no fingerprint. Registrar device/dtype/seed quando podem mudar saída. Cache hit somente se output íntegro, status válido e capabilities/configuração compatíveis. Não exigir determinismo do TTS; cache reutiliza resultado gravado.

| Alteração | Reprocessar | Reutilizar |
|---|---|---|
| Arquivo original / faixa ASR | preparação e todos descendentes | outros jobs independentes |
| Modelo ASR / parâmetros de chunk | ASR, merge, downstream | probe/preparação quando compatível |
| Idioma destino / glossário | tradução e descendentes | ASR, preparação |
| Edição de tradução de uma unidade | legenda destino, adaptação/TTS afetados e contexto dependente, timeline, mix, export/QA | ASR, unidades sem dependência |
| Perfil de voz | TTS e dependentes; adaptação quando `speech_rate` muda (§5.5.1) | ASR, tradução, legendas |
| Alteração de texto de dublagem | utterance e dependências temporais/QA/export | legendas fiéis, outros TTS sem dependência |
| Formato de exportação | mux/sidecars/QA final | áudio final, legendas |

Implementar invalidação por DAG real, não por regras vagas globais. Se contexto de tradução ou fit depender de unidades vizinhas, incluir esse dependency edge/fingerprint. Edição manual tem prioridade sobre resultado automático salvo decisão explícita de reset. Não reutilizar cache se original mudou; preservar versões exportadas. GC dry-run padrão: respeitar referências de jobs/revisões/exports/vozes e tasks `running`; GC só executa com o lock do worker adquirido; remover somente artefatos não referenciados após confirmação. Definir quota configurável e high-water mark, suspender fila ao faltar espaço; nunca remover mídia original ou export existente automaticamente.

## 9. Armazenamento e configuração

Workspace configurável fora do Git, padrão `%LOCALAPPDATA%/BABELITH` ou diretório escolhido. Separar modelos (cache HF/Ollama apontado explicitamente), assets de voz autorizados, banco, artefatos por hash e exports legíveis. Logs rotativos e limite configurável. Configuração global não altera jobs já enfileirados; snapshot congelado por revisão.

```text
workspace/
  db/babelith.sqlite3
  models/manifest.json
  artifacts/sha256/ab/<full-hash>.<ext>
  jobs/<job-id>/manifest.json
  tmp/<job-id>/<task-id>/<attempt-id>/
  logs/
  exports/<course-slug>/<media-slug>/<target>/<revision>/
  voices/
```

```yaml
schema_version: 1
execution:
  offline: true
  gpu_concurrency: 1
  allow_cpu_fallback: false
  allow_remote_providers: false
  max_attempts: 3
  engine_heartbeat_seconds: 10      # watchdog do subprocesso (§6.3), não lease de banco
  engine_stall_timeout_seconds: 300 # vivo sem progresso
  stage_max_occupancy_minutes: 30   # limite de lote por engine (§8.1)
  cpu_task_concurrency: 2
chunking:
  target_ms: 300000
  search_silence_ms: 15000
  overlap_ms: 2000
asr:
  engine: faster_whisper
  model: large-v3
  compute_type: int8_float16
  batch_size: 4
  vad: true
translation:
  engine: hy_mt2
  model: 1.8b
  glossary: digital-painting-en-zh-ptbr
  review_engine: null
adaptation:
  enabled: true             # obrigatório no modo dublagem; false exige aceite explícito
  engine: null              # LLM local aprovado no M0 (§5.5.1)
  safety_margin: 0.95       # budget_ms = janela × margem
  length_tolerance: 1.05
  default_speech_rate_sps: 5.5  # provisório até calibração da voz
  max_validation_retries: 2
  high_compression_warning: 0.6
tts:
  engine: omnivoice
  voice_profile: null # exigir seleção de uma voz instalada e autorizada
  max_fit_regenerations: 2
  min_tempo: 0.90
  max_tempo: 1.15
export:
  format: mkv
  keep_original_audio: true
  video_stream_copy: true
  allow_video_transcode: false
  bilingual_subtitles: true
  audio_mode: dub_only
  sample_rate: 48000
  loudness_lufs: -16
  true_peak_dbtp: -1
```

Este exemplo não é configuração executável até registry, modelo/revisão e voz serem resolvidos no M0/M1. Validar ranges e combinações; configuração inválida não cria tarefa. Armazenamento e modelos instalados são inspecionados por `doctor` e `models list`.

## 10. CLI e API local

### 10.1 CLI (contrato de intenção)

Nomes abaixo são alvo de implementação, não comandos disponíveis hoje. Usar `--help`, mensagens de erro claras e saída JSON opcional; exit code 0 sucesso, 2 input inválido, 3 dependência não disponível, 4 execução falhou/necessita intervenção (definir demais no M1). Job assíncrono pode retornar 0 pela criação, não significa processamento concluído.

```bash
babelith doctor --json
babelith models list
babelith models install <model-id>
babelith voices list
babelith import "D:\\Cursos\\Pintura" --recursive
babelith jobs create --media <id> --source auto --target pt-BR --mode full --profile balanced --voice <id>
babelith jobs list
babelith jobs status <job-id> --json
babelith worker run
babelith jobs pause <job-id>
babelith jobs resume <job-id>
babelith jobs retry <job-id>
babelith jobs cancel <job-id>
babelith export <job-id> --format mkv
babelith benchmark --suite <suite-id>
babelith cache gc --dry-run
```

### 10.2 API v1 (M7, antes se necessário para testes)

Base `/api/v1`. Request IDs, errors consistentes `{code,message,details,request_id}`; 400 entrada semântica inválida, 404 ausente, 409 conflito/estado incompatível, 422 schema inválido, 503 runtime indisponível. Listagens paginadas (`limit`, `cursor`), não retornar logs e texto de milhares de segmentos de uma só vez. Ações longas retornam 202 com job ID; SSE persistido com `Last-Event-ID` e replay limitado, cliente faz snapshot/refetch se cursor expirado. OpenAPI gerado, contratos testados.

| Método | Rota | Finalidade |
|---|---|---|
| GET | /health; /system/doctor | health rápido; diagnóstico detalhado |
| GET | /models; /voices; /profiles | catálogo instalado, capabilities, licenças, disponibilidade |
| POST | /model-installs | provisionamento explícito, status próprio; não iniciado por job |
| GET/POST | /courses | biblioteca e cadastro de curso |
| POST | /imports/preview; /imports/commit | descoberta de arquivos e confirmação/importação |
| GET | /media; /media/{id} | metadados e streams |
| POST/GET | /jobs | criar/listar, `Idempotency-Key` no POST |
| GET | /jobs/{id} | estado, etapas, métricas, revisão |
| POST | /jobs/{id}/pause; /resume; /cancel; /retry | ações de fila sob estado válido |
| GET | /jobs/{id}/events | SSE com event id |
| GET | /jobs/{id}/segments; /utterances; /issues | páginas com IDs e versões |
| PATCH | /jobs/{id}/translations/{unit_id} | edição com `expected_revision`/If-Match; nova revisão e invalidação |
| PATCH | /jobs/{id}/utterances/{id} | texto de fala/voz com controle de concorrência |
| POST | /jobs/{id}/issues/{issue_id}/resolve | resolução justificada |
| POST | /jobs/{id}/exports | enfileirar export e QA |
| GET | /artifacts/{id}/content | artefato autorizado, Range para preview de mídia/áudio |
| GET/POST | /glossaries | listar/criar; atualização gera versão |
| POST | /cache/gc/preview; /cache/gc/commit | limpeza confirmada com token de plano válido |

Usar IDs para servir mídia, nunca caminho arbitrário em query. Importação por caminho via CLI ou diretórios autorizados no backend; navegador não tem acesso livre ao filesystem, portanto UI web pode oferecer raízes configuradas e seletor de arquivos do backend limitado às raízes, sem upload desnecessário de gigabytes. Tauri pode oferecer diálogo nativo depois. Não expor API publicamente: bind 127.0.0.1, origem allowlist, validação Host/Origin, token local para mutações e conteúdo sensível, sem wildcard CORS; proteção CSRF conforme mecanismo escolhido. Não confiar que loopback sozinho basta contra páginas maliciosas e DNS rebinding. SSE autenticar por mecanismo local compatível sem segredo em URL. Desabilitar docs abertas na distribuição se necessário. Path traversal, symlink/reparse e argumentos maliciosos são testados.

## 11. Interface e experiência

M7 começa somente após pipeline CLI funcional e benchmark do vídeo longo. UI responsiva para desktop, estado persistido no backend, feedback sem bloqueio. Não exibir progresso fictício: mostrar quantidade de unidades concluídas/total por etapa, progresso global ponderado com método documentado, ETA somente com amostra suficiente e rotular estimativa. Se total desconhecido, usar indeterminado. Erros mostram causa, trecho, ação de retry ou configuração; logs detalhados sob demanda.

| Tela | Funções |
|---|---|
| Dashboard | vídeos/horas, fila, storage, GPU, status engines, falhas e revisão |
| Biblioteca | cursos, busca, idioma, duração, seleção em lote, import preview |
| Novo job | source/target, modo (subtitles/audio/full), perfil, voz, glossário, formato e custo de disco estimado; mostrar engines ausentes |
| Fila | pausa/cancelamento/retry, prioridade, etapas, chunks, eventos, histórico |
| Editor | player original/dublado quando disponível, timeline, transcrição original, tradução fiel, texto de fala editável, QA, gerar preview e comparar |
| Configurações | workspace, modelos, idioma, glossários, vozes, dispositivos, limites, modo offline |
| Exportações | arquivos, streams, avisos, hashes, sidecars, abrir pasta com segurança |

Player web pode não suportar MKV/multifaixa diretamente. MVP usa áudio de preview e timeline com mídia compatível ou proxy opcional; para MKV final usar player externo como VLC. Não recodificar vídeo só para prévia sem aceite quando gerar custo. Acessibilidade: teclado, labels, foco, avisos não baseados apenas em cor, suporte Unicode e escala Windows. Strings UI PT-BR inicialmente, internacionalização preparada sem exigir catálogo enorme.

## 12. Benchmark M0 — protocolo obrigatório

### 12.1 Build vs integrate

Instalar/testar, se compatíveis, pyVideoTrans, VideoLingo, SoniTranslate em ambiente isolado, usando somente modo local. Verificar qualidade, batch, retomada de falha, export multifaixa, edição seletiva e custo zero. Registrar versão, licença e problemas. Não incorporar código GPL ou outras dependências sem avaliar compatibilidade da licença do produto. Se um existente cobrir todos os requisitos, documentar opção de integração e pedir decisão do responsável antes de implementar produto próprio; não presumir que código pronto é incapaz.

Teste concreto por ferramenta, com a mesma amostra de ~10 min EN e ~10 min ZH e uma mídia ≥1 h: (1) produz legenda PT-BR e áudio dublado 100% local? (2) matar o processo no meio e reiniciar retoma sem refazer o concluído? (3) permite editar uma fala e regerar só ela? (4) exporta MKV com faixas original + dublada? (5) aguenta a mídia longa sem erro/OOM? (6) licença compatível com o uso pretendido? Registrar SIM/NÃO/PARCIAL com evidência. Decisão: se uma ferramenta atinge (1), (5) e (6) e qualidade comparável, o responsável escolhe entre **usar como está**, **contribuir/estender** ou **usar como referência** antes de iniciar o M1; implementar do zero exige registrar quais critérios falharam.

### 12.2 Corpus e método

Usar amostras locais/autorizadas (fora do Git), ~10 min inglês, ~10 min mandarim, ~10 min com fala difícil/música/termos artísticos; incluir silêncio longo, fronteira de chunk e fala rápida. Para validação de durabilidade, usar mídia autorizada ≥3 h; fixture sintética repetida serve para stress, não para afirmar qualidade linguística de aula real. Anotar trechos de referência manualmente (ideal: pessoa que compreende idioma fonte; se não disponível, declarar limitação). Separar trechos usados para ajustar parâmetros dos usados para avaliação final. Hash das amostras, sem registrar conteúdo sensível em repo. Executar warmup e pelo menos duas repetições das configurações finalistas; registrar cold start e warm separadamente, fechar outros consumidores GPU, informar temperatura/power mode e versão de driver. Não comparar configs com outputs incomparáveis sem explicar.

### 12.3 Métricas

| Métrica | Definição / instrumento |
|---|---|
| RTF por estágio e total | wall-clock segundos / duração original em segundos; distinguir RTF do TTS por duração de fala gerada; incluir load/unload e I/O no total |
| Pico VRAM/RAM | nvidia-smi/amostragem de processo + RSS/commit; registrar frequência de amostragem e limitações |
| Disco | bytes dos modelos, pico workspace e bytes finais |
| ASR | WER para texto tokenizado em inglês/português, CER para mandarim; normalização explicitada; omissões/erros de timestamps |
| Tradução | fidelidade humana, preservação de números/negações, termos do glossário e fluidez; medir cobertura de unidades; métricas automáticas auxiliares, não substitutas |
| TTS | escuta comparativa cega quando possível (1–5 naturalidade, inteligibilidade, consistência, sotaque PT-BR), clipping e silêncio; retranscrição auxiliar |
| Fit | % de utterances que cabem sem ajuste, com adaptação, com atempo, e bloqueadas; distribuição de erro de início/fim |
| Adaptação | % passthrough/adaptado/falha de validação; violações das regras de §5.5.1 (números, negações, glossário); avaliação humana de perda de sentido em amostra; erro de `estimated_ms` vs duração TTS medida |
| Resiliência | kill do processo em fase ASR/TTS/commit, restart, tarefas reaproveitadas, checksums preservados e ausência de outputs duplicados |
| Custo | energia opcional medida na tomada ou estimativa explícita; zero chamadas pagas no fluxo local |

Registrar em `docs/benchmarks/M0.md` e CSV/JSON com `run_id, corpus_hash, duration_s, locale, engine_id, model_revision, config_hash, cold_start_s, wall_s, rtf, peak_vram_mb, peak_ram_mb, disk_peak_bytes, metrics, errors, notes`. Quando métrica não disponível, null/NA + motivo, nunca zero inventado.

### 12.4 Gates para seleção

Obrigatórios: licença adequada ao uso pretendido, execução local offline após instalação, idioma necessário, saída correta em amostra, compatibilidade real no Windows ou fallback documentado, ausência de OOM não recuperável no perfil escolhido. Comparar finalistas por fidelidade, naturalidade, fit e RTF; não escolher simplesmente maior modelo. Alvos propostos: cobertura estrutural 100% (cada unidade traduzida ou issue), zero sobreposição não autorizada, zero truncamento silencioso, nenhuma falha não recuperável no smoke; avaliação humana média de voz ≥4/5 desejável, RTF ≤1 desejável, ambos metas e não evidência de viabilidade. Se qualidade/tempo não atingir objetivo, documentar tradeoff e selecionar perfil mais estável com aceite explícito.

### 12.5 Plano mínimo de comparação

1. Provar FFmpeg + 2 min de áudio → Faster-Whisper → SRT (inclui Windows/CUDA).
2. Comparar Large-v3/Turbo e Qwen3-ASR nos dois idiomas; descartar candidatos incompatíveis com justificativa.
3. Comparar Hy-MT2 1.8B/7B viável e Qwen local em unidades iguais e glossário; medir erros críticos.
4. Medir a expansão de duração da tradução fiel por par de idiomas (EN→PT-BR, ZH→PT-BR) e comparar 2 LLMs locais de adaptação (§5.5.1) nas mesmas utterances: cumprimento das regras, perda de sentido avaliada por humano, VRAM e RTF. Confirmar que LLM e TTS não precisam coexistir na VRAM.
5. Comparar OmniVoice/Qwen3-TTS e, se necessário, VoxCPM2 em mesmas falas, mesmo idioma/voz equivalente autorizada, duração alvo; comparar timbre e clareza em sequência longa.
6. Juntar vencedores em 10 min end-to-end por idioma. Medir uso de memória liberada entre engines, disco e RTF; testar sem rede após downloads.
7. Definir perfil inicial e fallback; adiar integração dos perdedores. Vídeo real ≥3 h é gate de M2/M6, não pré-requisito para protótipo M0.

Se Claude estiver em ambiente remoto sem GPU, criar harness e testes fake/CPU pequenos, marcar GPU/voz como `NOT_RUN`, instruir execução local reproduzível e **não passar o gate M0 real** até resultados fornecidos. Não instalar pesos enormes por padrão nem gastar APIs durante teste. Agente pode preparar etapas independentes explicitamente aprovadas, sem fingir seleção validada.

## 13. Roadmap e critérios de aceitação

Cada milestone deve ser uma entrega verificável, com código, testes, docs e relatório de gate. Não implementar todos de uma vez. O estado de cada gate é `PASS`, `FAIL`, `BLOCKED` ou `NOT_RUN`; `NOT_RUN` não equivale a PASS. Os testes que exigem GPU ou avaliação humana são executados no ambiente de referência. Testes automatizados devem passar antes de encerrar uma entrega. Dependências podem ser antecipadas apenas quando necessárias para demonstrar a fase e justificadas. Sem estimativa de prazo antes de M0.

| Milestone | Entrega e escopo | Gate obrigatório |
|---|---|---|
| M0 — viabilidade | Doctor, harness, avaliação build vs integrate, prova curta ASR→tradução→TTS→mux, relatório de candidatos/locks/licenças | Dois idiomas em amostras reais, output reproduzível, benchmark e offline; decisão de continuar/reutilizar aprovada |
| M1 — fundação | Core Python, CLI, migrations, import/probe, workspace, engine protocols, adapter fake, scheduler mínimo, logs | Fixture Unicode importada, CLI funciona, DB migrável, contratos e testes de idempotência/paths passam; instalação core sem pesos; supervisor com runtime fake persistente (JSONL, Job Object, watchdog) e lock de worker único testados no Windows |
| M2 — transcrição robusta | Planejamento de chunks, VAD, ASR escolhido, timestamps, merge, SRT original, checkpoints/recovery, runtime persistente de engine, proteção contra alucinação | Aula ≥3 h, interrupção em dois pontos e restart sem repetir chunks válidos; fronteiras, silêncio e offsets verificados; modelo ASR carregado uma vez por estágio; zero loops de repetição não sinalizados e nenhum texto em região de silêncio sem issue; métricas registradas |
| M3 — tradução contextual | Glossários, unidades, contexto, engine escolhida, tradução/revisão, SRTs | EN/ZH→PT-BR, cobertura de IDs, números e glossário revisados; alterar destino não repete ASR; saída inválida gera issue; re-segmentação sem perda/duplicação de texto; **modo legendas utilizável**: export de SRT/VTT original e PT-BR como sidecars no diretório de exports (nunca ao lado do original), sem mux (mux com legendas fica no M5) |
| M4 — dublagem | Voice profiles com calibração de `speech_rate`, adaptação de fala por LLM (§5.5.1), TTS por utterance, cache/preview, reprocessamento seletivo | Voz autorizada/nativa validada, frase longa/silêncio testados, sem OOM não recuperável; editar uma fala não sintetiza todas; comparação de naturalidade documentada; adaptação sem violação das regras de números/negações/glossário no corpus de avaliação, métricas de passthrough/compressão/erro de estimativa registradas para EN e ZH |
| M5 — sincronização e export | Fit, timeline streaming, mix dub_only, normalização, MKV/sidecars e manifesto | Áudio original + traduzido e legendas selecionáveis; duração/offset dentro de tolerância, sem drift/overlap não aprovado; vídeo stream-copy comprovado quando possível; originais intactos |
| M6 — lote e resiliência | Prioridade, pause/resume/cancel/retry, import pasta, quotas, recuperação, GC, QA estrutural | Curso com vários vídeos e ≥3 h end-to-end; kill durante ASR/TTS/commit, disco insuficiente e OOM injetados; sem jobs presos/artefatos inválidos; offline real |
| M7 — UI local | FastAPI, SSE, React, dashboard, fila, editor, preview, settings, export | E2E importa mídia de teste, acompanha progresso, pausa/retoma, edita trecho, reexporta; segurança loopback e Unicode testadas; sem ações simuladas |
| M8 — qualidade avançada | Retranscrição TTS opcional, QA de termos/omissões, aprimoramento de adaptação, avaliação de separação/diarização se necessário | Baseline vs nova estratégia medidos no corpus reservado; melhoria sem regressões críticas; sem dependência paga |
| M9 — distribuição | Bootstrap Windows, gerenciamento de versões de modelos, runbook, empacotamento desktop se justificado | Instalação limpa em máquina Windows, fluxo provisionar→offline→export, backup/restore/upgrade e desinstalação sem apagar originais |

**Primeira entrega útil:** fim do M3, modo legendas via CLI — já permite assistir aulas com legenda PT-BR fiel enquanto a dublagem é construída, e o uso real orienta prioridades de M4+. **MVP técnico:** M0–M6, usável por CLI para biblioteca real. **MVP de produto:** M7, utilizável sem terminal. M8/M9 são extensões, não bloquear utilidade do pipeline. QA estrutural, privacidade e segurança existem desde a fundação, não devem ser adiadas até M8.

### 13.1 Critérios globais de aceite do MVP técnico

- AC-01: duas aulas autorizadas EN→PT-BR e ZH→PT-BR produzem legenda fiel e áudio dublado; pelo menos uma aula real ≥3 h end-to-end, com relatório de RTF, hardware e QA.
- AC-02: todas as unidades de fala têm tradução e status TTS ou issue explícita; nenhuma omissão, sobreposição, corte ou fallback silencioso. Exceções aprovadas registradas e exibidas na exportação.
- AC-03: kill/restart durante ASR e TTS reaproveita tarefas concluídas íntegras; teste de crash entre promoção de artefato e commit; sem double commit ou lock de GPU residual.
- AC-04: edição de utterance ou tradução cria nova revisão e reaproveita dependências não afetadas; export anterior continua disponível.
- AC-05: MKV contém faixa original e dublada, legendas originais/traduzidas, metadata, e duração coerente. Stream copy para vídeo compatível confirmado por codec e hash de pacotes decodificados/bitstream conforme teste documentado; não exigir hash do container final igual ao original. Validar tolerância de duração inicialmente 100 ms ou granularidade maior inevitável de frame/codec, documentada. Tolerância de mídia não é permissão para cortar fala.
- AC-06: processamento funciona após bloquear rede e provisionar localmente; não exige chave/API/assinatura. A instalação e eventual download autorizado são fases separadas.
- AC-07: originais têm hashes inalterados, saída sem overwrite, proteção de paths. Erros de disco, codec, modelo ausente e idioma não suportado geram mensagens acionáveis.
- AC-08: qualidade perceptiva documentada por falante PT-BR, incluindo sotaque e terminologia; avaliação de fidelidade de mandarim por pessoa qualificada quando disponível, ou limitação explicitada. Metas de qualidade não podem ser declaradas cumpridas apenas por ASR de validação.
- AC-09: pipeline opera em memória limitada no hardware de referência, respeita um consumidor GPU, encerra runtime e libera VRAM; qualquer limitação de dispositivo é registrada.
- AC-10: instalação reproduzível com locks, versões de modelos, licenças e `doctor`; unit/integration sem downloads grandes, relatório separado dos testes de hardware.

## 14. Estratégia de testes

**Unit:** intervalos, chunk planner, merge/dedup CJK/Unicode, detectores de alucinação (compressão, n-gramas, texto em silêncio, frases-fantasma), normalização OpenCC, re-segmentação em sentenças (invariante sem perda/duplicação, CJK sem pontuação), distribuição de cues por unidade traduzida, ancoragem de início no VAD, contagem de sílabas PT-BR e validação de adaptação (§5.5.1), escolha de engine do scheduler por estágio, VAD sem fala, normalização de BCP-47, glossário, mapeamento de traduções, formatos SRT/VTT, cálculo de amostras, fit e thresholds, fingerprint canônico, transições, validação Pydantic, classificação de erro, restrições de paths e geração de argumentos FFmpeg.

**Integration:** SQLite temporário com migrations, segunda instância do worker recusada pelo lock, recuperação de tasks `running` de sessão anterior, commit idempotente repetido, protocolo JSONL com runtime fake que polui stdout, Job Object encerrando processo-neto, rollback, commit de artefato, cache corrompido, GC referencial, cancelamento e subprocessos fake, restart. FFmpeg em fixtures geradas (sine, silêncios, múltiplas faixas, PTS não zero, VFR, metadata, nome Unicode e arquivo inválido). Não exigir GPU na CI comum. Marcas `gpu`, `models`, `slow`, `manual`; testes pulados são reportados, não apresentados como sucesso completo.

**E2E:** adapter fake determinístico com artefatos válidos para transcrição/tradução/TTS simuladas, incluindo falhas injetadas; validação real do mux com FFmpeg. Fixture pequena de áudio autorizado para smoke real, maior fora do Git. Testes manuais: escuta de voz, fidelidade pedagógica, benchmark Windows, 3 h reais, offline, stress de curso. Testes de UI com Playwright somente a partir de M7.

**Fault injection:** simular encerramento durante download, extração, ASR, tradução, TTS, rename, antes/depois commit, cancelamento, perda de disco, mudança do arquivo de origem, falha de saída, timeout, dependência incompatível, OOM, processo filho órfão, duas instâncias do worker. Verificar que erro é visível, outputs íntegros continuam válidos e recuperação não duplica dados.

**Qualidade de código:** format/lint, typing, pytest, migrations upgrade de versão anterior, frontend build/test. Cobertura focada em lógica crítica, não estabelecer percentual arbitrário que estimule testes sem valor. Nunca remover assertions ou desabilitar testes para aprovar milestone. CI automatiza core e fixtures; hardware real tem roteiro local. Registrar comando, exit code e contagem reais no gate.

## 15. Segurança, privacidade, direitos e operação

- Mídia e voz são potencialmente sensíveis. Não enviar conteúdo, caminho, hash ou logs a terceiros automaticamente. Proteger diretório local pelas permissões do usuário; não prometer criptografia em repouso sem implementá-la. Nunca salvar API keys em SQLite/logs; futuros providers opt-in usar keyring do SO, escopo mínimo e estimativa de custo/limite antes de uso.
- Arquivos e transcrições são dados não confiáveis. FFmpeg em subprocesso sem shell, parâmetros validados, paths permitidos e limites de memória/tempo; bloquear protocolos remotos nos inputs locais quando aplicável, manter binários atualizados e testados. Não renderizar HTML de transcrições nem permitir execução de instruções embutidas. Não seguir links que escapem do workspace; validar path final, inclusive reparse points Windows. Falhas devem preservar originais.
- Model registry com revisão fixa, fonte, licenças e checksums; revisão de dependências e eventual SBOM para distribuição. Não presumir que código Apache/MIT implica pesos/vozes sob a mesma licença. Verificar licenças FFmpeg conforme build e obrigações de redistribuição. Não copiar código de soluções GPL sem decisão de licenciamento compatível. O código do repositório é Apache-2.0, decidido pelo responsável em 2026-12-08 (ADR 0010); a licença não se estende a pesos, vozes ou binários de terceiros. Uso pessoal não é autorização universal de obras derivadas. Processar somente mídia que o usuário tem direito de utilizar; não contornar proteção, redistribuir conteúdo de terceiros ou imitar voz sem autorização. Registrar consentimento/licença de referências vocais. Isto não substitui avaliação jurídica.
- Runbook: `doctor`, provisionamento, seleção de pasta, fila, diagnóstico OOM, dependência, path, disco, logs, restart, cache GC, backup e restore. Backup SQLite via API consistente (não copiar arquivo WAL ativo isoladamente); incluir manifests e artefatos referenciados, sem duplicar originais/modelos desnecessariamente. Restore em workspace separado e verificação de hashes. Migração com backup e recuperação documentada.
- Retenção: logs rotativos, temporários de falha conservados por período configurável para diagnóstico; cache limpo via plano confirmado; exports e originais nunca apagados por GC. Interface oferece estimativa de espaço, não promete liberar disco removendo arquivos de usuário sem consentimento.

## 16. Riscos, alternativas e decisões futuras

| Risco | Mitigação / gatilho |
|---|---|
| TTS não cabe em 8 GB ou é muito lento | Benchmark primeiro; reduzir batch, variante menor, CPU/offload quando autorizado; manter voz escolhida consistente; rever RTF alvo |
| Português com sotaque ruim | Testar preset/referência nativa licenciada, comparar TTS; não clonar professor por default |
| Tradução perde conteúdo | Separar legenda fiel de adaptação; contexto/glossário, QA de números/negações, revisão de trechos sinalizados |
| ASR erra chinês/dialetos | Qwen3-ASR vs Whisper, override locale, revisão e aligned timestamps; não afirmar cobertura de todos dialetos |
| Vídeo longo esgota disco | PCM segmentado/streaming, orçamento e quota, sidecars e cache GC explícito |
| Drift / timestamps incorretos | PTS mapping, índices absolutos de amostra, fixtures VFR/offset e QA; não concatenar falas |
| Dependências CUDA conflitam | runtimes isolados e versões fixas; Windows smoke, fallback documentado; `doctor` carrega cada runtime e executa kernel real (§2) |
| Whisper alucina ou entra em loop em aula longa | `condition_on_previous_text=False`, detectores e retry por segmento (§5.2); issue visível em vez de texto lixo |
| Load/unload de modelo domina o tempo total | runtime persistente e agendamento por estágio (ADR 017); medir tempo de load separado no benchmark |
| Repositório/ambientes em pasta sincronizada (OneDrive) | mover repo para fora antes do M1; `doctor` alerta (§2) |
| Projeto open source já satisfaz tudo | M0 avaliar integração em vez de reimplementar; responsável decide |
| Desempenho real abaixo de expectativas | Documentar RTF por etapa e otimizar gargalo medido, não trocar todo pipeline |
| Custo comercial inesperado | provider remoto inexistente no MVP; futura extensão desabilitada por default, confirmação/cota e custo estimado |
| Direitos/uso de pesos e vozes | verificar licenças específicas antes de distribuir; voz autorizada; escopo pessoal |

Opção híbrida futura: provider de transcrição/tradução/TTS remoto implementa os mesmos contratos, capability `local_only=false`, habilitação explícita por job, orçamento e consentimento para envio; registrar chamadas e custos reais, sem fallback automático. Não integrar ElevenLabs, OpenAI, HeyGen ou Rask no MVP. Se modelo local não atingir resultado desejado, decisão de pagar deve ser separada da viabilidade do núcleo gratuito.

## 17. Fontes técnicas e decisões a validar

Consultas aos repositórios oficiais em 2026-11-29 confirmaram a existência/documentação dos candidatos principais; não equivalem a instalação ou benchmark local. Referências adicionais são pontos de partida a conferir na revisão utilizada. Fixar commits, versões e licenças no relatório M0; URLs `main`/`master` são mutáveis.

- Faster-Whisper: https://github.com/SYSTRAN/faster-whisper — inferência CTranslate2, quantização `int8_float16`, batching e VAD.
- Qwen3-ASR: https://github.com/QwenLM/Qwen3-ASR — 0.6B/1.7B e ForcedAligner 0.6B.
- Hy-MT2: https://github.com/Tencent-Hunyuan/Hy-MT2 — variantes 1.8B/7B e modelos maiores (não recomendados inicialmente).
- OmniVoice: https://github.com/k2-fsa/OmniVoice e https://github.com/k2-fsa/OmniVoice/blob/master/docs/generation-parameters.md — parâmetros de geração e duração.
- Qwen3-TTS: https://github.com/QwenLM/Qwen3-TTS — variantes e idiomas; verificar voz/artefato e versão.
- VoxCPM: https://github.com/OpenBMB/VoxCPM — alternativa, confirmar versão, capacidades, licença e desempenho.
- Outros candidatos: https://github.com/resemble-ai/chatterbox ; https://github.com/FunAudioLLM/CosyVoice ; https://github.com/m-bain/whisperX ; https://github.com/facebookresearch/demucs ; https://github.com/OHF-Voice/piper1-gpl ; https://github.com/ggml-org/whisper.cpp .
- Soluções existentes para M0: https://github.com/jianchang512/pyvideotrans ; https://github.com/Huanshere/VideoLingo ; https://github.com/R3gm/SoniTranslate .
- Ferramentas: https://ffmpeg.org/documentation.html ; https://sqlite.org/wal.html ; https://docs.astral.sh/uv/ ; https://fastapi.tiangolo.com/ ; https://ollama.com/ ; https://github.com/ggml-org/llama.cpp .

**Pendências de decisão:** (a) resultado build vs integrate; (b) modelos e runtimes vencedores e voice profile PT-BR; (c) espaço real disponível; (d) origem/consentimento da voz; (e) licenciamento do repositório se for público; (f) preferência de distribuição desktop futura; (g) corpus de teste autorizado; (h) tolerâncias finais após evidência; (i) ~~nome do projeto~~ — **decidido: BABELITH** (pacote `babelith`, CLI `babelith`, workspace `%LOCALAPPDATA%/BABELITH`); (j) sintoma da falha do sistema anterior — **desconhecido** (sistema de >1 ano, repositório indisponível); por isso o M0 MUST reproduzir o cenário de risco com Faster-Whisper sem proteções em mídia ≥1 h e registrar o modo de falha observado (travamento, OOM, loop/alucinação ou nenhum), e o M2 mantém todas as proteções de §5.2. Nenhuma delas autoriza usar APIs pagas ou declarar sucesso sem teste. O responsável pode aprovar ADRs modificando defaults com base no M0.

## 18. Definition of Done e handoff

Cada milestone entrega: código revisado e limitado ao escopo, testes novos/relevantes, documentação de setup e uso, migrações (se houver), registro das decisões e benchmark quando aplicável, lista de arquivos alterados, comandos realmente executados e resultados, riscos/pêndencias e instruções reproduzíveis para validações locais não executadas. Não reportar milestone concluído se gate obrigatório está `BLOCKED` ou `NOT_RUN`. Atualizar `docs/STATUS.md` com data, milestone, gate, evidência e próxima tarefa. Preservar todos os requisitos já validados; não alterar as specs para se adaptar silenciosamente a falhas de implementação.

**Próxima ação:** iniciar M0 com inventário do ambiente, harness mínimo, pesquisa de compatibilidade/licenças e prova curta. Só escolher modelos padrão após comparação real; só desenvolver GUI após M6. O objetivo central é produzir uma biblioteca dublada útil, confiável e sem mensalidade, não acumular engines ou funcionalidades sem necessidade.
