# M0 — Modelos, binários e runtimes

Downloads aprovados pelo usuário em 2026-11-29 ("permito baixar o que for necessário").
Tudo fica em `%LOCALAPPDATA%/BABELITH` (workspace), fora do Git. A revisão de cada modelo fica
gravada em `<ws>/models/<id>/.revision`.

## Modelos

| id no workspace | Origem (Hugging Face) | Revisão | Tamanho | Licença dos pesos | Uso no M0 |
|---|---|---|---|---|---|
| `faster-whisper-tiny` | Systran/faster-whisper-tiny | `d90ca5fe260221311c53c58e660288d3deb8d356` | 75 MB | MIT | probe de GPU |
| `large-v3` | Systran/faster-whisper-large-v3 | `edaa852ec7e145841d8ffdb056a99866b5f0a478` | 2.9 GB | MIT | ASR |
| `large-v3-turbo` | deepdml/faster-whisper-large-v3-turbo-ct2 | `4df90f75321148c3a29a9e2351b7ddf8f5b115a8` | 1.6 GB | MIT | ASR |
| `qwen3-asr-1.7b` | Qwen/Qwen3-ASR-1.7B | `7278e1e70fe206f11671096ffdd38061171dd6e5` | 4.4 GB | Apache-2.0 | ASR |
| `hy-mt2-1.8b` | tencent/Hy-MT2-1.8B | `9a341cd1b679d3efd23b46e847b01745a71ed792` | 3.9 GB | Apache-2.0 | tradução |
| `hy-mt2-7b` | tencent/Hy-MT2-7B | `9b0eb4e8f001def3e5ff6469a0ac96fdb39ec223` | 15 GB | Apache-2.0 | tradução (nf4) |
| `gguf/qwen3.5-9b-q4km` | unsloth/Qwen3.5-9B-GGUF (`Qwen3.5-9B-Q4_K_M.gguf`) | `3885219b6810b007914f3a7950a8d1b469d598a5` | 5.3 GB | Apache-2.0 | tradução LLM, adaptação |
| `gguf/qwen3.5-4b-q8` | unsloth/Qwen3.5-4B-GGUF (`Qwen3.5-4B-Q8_0.gguf`) | `e87f176479d0855a907a41277aca2f8ee7a09523` | 4.2 GB | Apache-2.0 | tradução LLM, adaptação |
| `omnivoice` | k2-fsa/OmniVoice | `3fc979d1cd72492cd679c5ac2611e0d7ac047ba1` | 3.1 GB | **CC-BY-NC** (código Apache-2.0) | TTS |
| `qwen3-tts-1.7b-customvoice` | Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice | `0c0e3051f131929182e2c023b9537f8b1c68adfe` | 4.3 GB | Apache-2.0 | voz de referência sintética |
| `qwen3-tts-1.7b-base` | Qwen/Qwen3-TTS-12Hz-1.7B-Base | `fd4b254389122332181a7c3db7f27e918eec64e3` | 4.3 GB | Apache-2.0 | TTS (clonagem) |
| `qwen3-tts-tokenizer-12hz` | Qwen/Qwen3-TTS-Tokenizer-12Hz | `7dd38ad4e9bad454aae9cd937d0cd577604fe229` | 651 MB | Apache-2.0 | tokenizer do Qwen3-TTS |

SHA-256 dos GGUF: `<ws>/models/gguf/<id>/SHA256`.

**Atenção à licença:** os pesos do OmniVoice são CC-BY-NC por causa dos dados de treino
(Emilia). Uso pessoal e não comercial está ok; qualquer uso comercial exige outro TTS.

## Binários

| Binário | Origem | Versão | Verificação |
|---|---|---|---|
| FFmpeg/FFprobe | winget `Gyan.FFmpeg` | 9.1 full_build | `babelith doctor` PASS |
| llama.cpp `llama-server` | github.com/ggml-org/llama.cpp release `b12847` (`llama-b12847-bin-win-cuda-12.4-x64.zip` + `cudart-llama-bin-win-cuda-12.4-x64.zip`) | 1.1.0-dev build 12847, commit `e18d1b215` | SHA-256 dos zips em `<ws>/bin/llama.cpp/b12847/SHA256SUMS.txt` |

## Runtimes isolados (`runtimes/<nome>`, `uv.lock` próprio)

| Runtime | Bibliotecas principais | Tamanho do `.venv` | Probe |
|---|---|---|---|
| `faster_whisper` | faster-whisper 1.2.1, ctranslate2 4.9.1, nvidia-cublas-cu12 12.9.2.10, nvidia-cudnn-cu12 9.28.1.4 | 2.2 GB | PASS (kernel em cuda:0) |
| `qwen3_asr` | qwen-asr 0.0.6, torch 2.11.0+cu128, transformers 4.57.6 | 4.9 GB | a rodar |
| `hy_mt2` | torch 2.11.0+cu128, transformers 5.24.1, bitsandbytes 0.50.2 | 4.5 GB | a rodar |
| `omnivoice` | omnivoice 0.2.1, torch 2.11.0+cu128, transformers 5.24.1 | 4.8 GB | a rodar |
| `qwen3_tts` | qwen-tts 0.1.1, torch 2.11.0+cu128, transformers 4.57.3 | 4.8 GB | a rodar |

## Decisões sobre modelos

- **Hy-MT2-7B pela Transformers em nf4**, não pelo GGUF oficial: o GGUF depende do kernel
  STQ do PR #22836 do llama.cpp, que não está nas releases.
- **Qwen3-ASR sem ForcedAligner** (fora do M0): janelas fixas de 30 s viram segmentos. Serve
  para comparar o texto, não para temporizar legendas.
- **LLM de adaptação:** Qwen3.5 9B Q4_K_M e 4B Q8_0, com o modo "thinking" desligado
  (`chat_template_kwargs.enable_thinking=false`).
- **Voz:** sintética (preset "Aiden" do Qwen3-TTS CustomVoice falando PT-BR), usada como
  referência de clonagem nos dois TTS. Nenhuma voz de pessoa real foi usada.
