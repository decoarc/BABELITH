# M0 — Build vs integrate (spec §12.1)

Estado: **avaliação documental concluída; teste prático do pyVideoTrans feito em en_10min (commit `af477722`)** (pyVideoTrans
instalado em `C:\dev\m0-eval\pyvideotrans`). As colunas marcadas "doc" vêm da documentação
oficial no commit fixado; só viram SIM/NÃO definitivos depois do teste prático.

Critérios da §12.1: (1) legenda PT-BR + áudio dublado 100 % local; (2) matar no meio e
retomar sem refazer o concluído; (3) editar uma fala e regerar só ela; (4) exportar MKV com
faixa original + dublada; (5) aguentar mídia ≥ 1 h sem erro/OOM; (6) licença compatível.

| Ferramenta | Commit | Licença do código | (1) local | (2) retomada | (3) edição seletiva | (4) MKV multifaixa | (5) mídia longa | (6) licença |
|---|---|---|---|---|---|---|---|---|
| pyVideoTrans | `fcbd752958df` (doc) / `af477722` (teste) | GPL-3.0 | doc: SIM — Faster-Whisper, Qwen3-ASR, HY-MT2, OmniVoice, Qwen3-TTS locais; Ollama para LLM | doc: PARCIAL — "pausa e revisão em cada etapa"; retomada após kill não documentada | doc: SIM — revisão manual por etapa (GUI) | doc: não documentado (saída padrão é MP4 com áudio substituído) | a testar | PARCIAL — GPL-3.0: uso pessoal ok; incorporar código obriga o produto a ser GPL |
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

## Teste prático — pyVideoTrans `af477722`, en_10min (2026-11-30)

Comando: `cli.py --task vtv`, faster-whisper large-v3 (CUDA), Hy-MT2 1.8B, Qwen3-TTS 1.7B
voz Aiden, `--voice_autorate`, `--subtitle_type 4`, `HF_HUB_OFFLINE=1`. Mesmos modelos do e2e
BABELITH `m0-20261130T142626-71588a` (mas TTS CustomVoice, não clone).

| Item | pyVideoTrans | BABELITH (e2e en_10min) |
|---|---|---|
| (1) 100 % local | SIM, com ressalva: o TTS local fixa `model_name="0.6B"` (`videotrans/tts/_qwenttslocal.py:40`) e ignora `--tts_model_name`; offline, a 1ª execução falhou tentando baixar o 0.6B. Contornado com hardlink 1.7B → pastas 0.6B | SIM |
| (2) retomada | PARCIAL: após a falha no TTS, a nova execução com `--no-clear-cache` reaproveitou ASR e tradução (cache por hash do arquivo) e foi direto ao TTS. Matar no meio de uma etapa não foi testado | não implementado no M0 (scripts) |
| (4) saída | **NÃO**: MP4 com 1 faixa de áudio (só a dublagem; o original não fica como faixa) e 1 legenda `mov_text` bilíngue rotulada `zho`. Áudios separados `en.m4a`/`pt-br.m4a` ficam ao lado. Vídeo copiado sem recodificar (MD5 dos pacotes igual ao original) | SIM: MKV com original + dublagem + 2 SRT; pacotes de vídeo idênticos |
| Ajuste de duração | sem adaptação de texto; acelera o áudio (pydub, Rubberband ausente): 12/54 trechos acelerados, média 1,40×, máx. 2,06× | adaptação do texto por LLM antes do TTS; 8 sobreposições (5,6 s), sem aceleração |
| Unidades | 99 legendas → 54 trechos de TTS (agrupados) | 60 unidades |
| Tempo | ASR ~2 min, tradução ~5 min, TTS 2758 s (RTF 4,6) | TTS RTF 2,62; total ver `m0_runs.jsonl` |
| (5) mídia longa | não testado | não testado |

Conclusão do teste: o pyVideoTrans entrega o pipeline completo localmente, mas não cumpre
(4) sem pós-processamento e resolve duração acelerando a fala (até 2×), que é justamente o
que o BABELITH evita com a adaptação de texto. Avaliação de qualidade auditiva pendente do
usuário (`C:\dev\m0-eval\out\en_10min\en_10min.mp4`).

## Recomendação

Com o teste prático: o pyVideoTrans passa em (1) com ressalva e em (2) parcialmente, falha em
(4) e não foi testado em (5). Recomendação provisória: **usar como referência** (ideias de
cache por etapa e agrupamento de trechos), sem integrar; a GPL-3.0 e a ausência de adaptação
de texto pesam contra integrar. **Decisão do usuário (2026-11-30): construir o BABELITH e usar o pyVideoTrans como referência.**
