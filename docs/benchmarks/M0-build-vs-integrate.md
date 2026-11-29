# M0 — Build vs integrate (spec §12.1)

Estado: **avaliação documental concluída; testes práticos em andamento** (pyVideoTrans
instalado em `C:\dev\m0-eval\pyvideotrans`). As colunas marcadas "doc" vêm da documentação
oficial no commit fixado; só viram SIM/NÃO definitivos depois do teste prático.

Critérios da §12.1: (1) legenda PT-BR + áudio dublado 100 % local; (2) matar no meio e
retomar sem refazer o concluído; (3) editar uma fala e regerar só ela; (4) exportar MKV com
faixa original + dublada; (5) aguentar mídia ≥ 1 h sem erro/OOM; (6) licença compatível.

| Ferramenta | Commit | Licença do código | (1) local | (2) retomada | (3) edição seletiva | (4) MKV multifaixa | (5) mídia longa | (6) licença |
|---|---|---|---|---|---|---|---|---|
| pyVideoTrans | `fcbd752958df` (2026-11-29) | GPL-3.0 | doc: SIM — Faster-Whisper, Qwen3-ASR, HY-MT2, OmniVoice, Qwen3-TTS locais; Ollama para LLM | doc: PARCIAL — "pausa e revisão em cada etapa"; retomada após kill não documentada | doc: SIM — revisão manual por etapa (GUI) | doc: não documentado (saída padrão é MP4 com áudio substituído) | a testar | PARCIAL — GPL-3.0: uso pessoal ok; incorporar código obriga o produto a ser GPL |
| VideoLingo | `d2d5a046d975` (2026-11-13) | Apache-2.0 | doc: PARCIAL — ASR local (Qwen3-ASR + ForcedAligner); LLM via API OpenAI-compatível (pode ser local); TTS local só GPT-SoVITS/F5-TTS | doc: SIM — "pause, resume, or stop at any step"; cache de respostas do LLM | doc: não documentado | doc: não documentado | a testar | SIM (Apache-2.0) |
| SoniTranslate | `70b6390a413b` (2025-08-29) | Apache-2.0 | doc: PARCIAL — WhisperX local; TTS local Piper/XTTS; tradução padrão via Google (online) | doc: não documentado | doc: PARCIAL — edita a legenda traduzida e regera | doc: não documentado | a testar | PARCIAL — código Apache-2.0, mas pyannote exige aceite de licença no HF; CUDA 11.8 / testado só em Linux |

## Observações

- O **pyVideoTrans** é o mais próximo do escopo: usa os mesmos modelos escolhidos no M0
  (Faster-Whisper, HY-MT2, OmniVoice, Qwen3-TTS), tem CLI (`cli.py --task vtv`) e edição por
  etapa. A GPL-3.0 é o ponto de decisão: usar como ferramenta externa é compatível com uso
  pessoal; copiar código para o BABELITH obrigaria o BABELITH a ser GPL.
- O **VideoLingo** depende de um LLM com saída JSON estruturada e foi pensado para APIs;
  dá para apontar para o `llama-server` local, mas a qualidade com modelos de 4–9B não é
  garantida pelo próprio projeto.
- O **SoniTranslate** está parado desde 2025-08, foi testado só em Linux com CUDA 11.8 e usa
  tradução online por padrão.

## Recomendação

Pendente do teste prático do pyVideoTrans nos critérios (1), (2), (4) e (5). Se ele passar
em (1), (5) e (6), a decisão (usar como está, contribuir/estender, usar como referência)
fica com o usuário antes do M1.
