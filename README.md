# BABELITH

[![CI](https://github.com/decoarc/BABELITH/actions/workflows/ci.yml/badge.svg)](https://github.com/decoarc/BABELITH/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Release](https://img.shields.io/github/v/release/decoarc/BABELITH?include_prereleases)](https://github.com/decoarc/BABELITH/releases)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab)
![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078d4)

**English** · [Português (Brasil)](README.pt-BR.md)

**Subtitle and dub entire video courses into Brazilian Portuguese, fully offline, on your own GPU.**

BABELITH takes lessons recorded in English or Mandarin and turns them into Portuguese (PT-BR) subtitles and a Portuguese voice track. Everything runs locally: no paid APIs, no cloud, no byte of your media leaves the machine. Your original files are never modified.

It is built for long material: a course of many multi-hour videos can sit in the queue for days, survive a reboot, and resume only what is left.

> **Status: alpha.** The pipeline and the desktop UI work end to end and are covered by about 860 tests, but the full real-GPU acceptance runs (3-hour course, offline) are still pending. Expect rough edges. See [`docs/STATUS.md`](docs/STATUS.md).

## What it does

```
video (EN / ZH) ─► transcription ─► contextual translation ─► speech adaptation ─► TTS ─► fit & mix ─► MKV
                   faster-whisper    Hy-MT2 + glossary          local LLM            OmniVoice
```

- **Subtitles:** original and PT-BR subtitles, exported as SRT and VTT.
- **Dubbing:** a PT-BR voice track, each line fitted to the timing of the original line and loudness-normalized, with the same length as the source.
- **MKV export:** copied video, original audio, the PT-BR dub as the default track, and the subtitles. The result is verified after it is written.
- **Selective editing:** fix one line of the dub and only that line is synthesized again.
- **Honest review:** problems become issues; blockers stop the export until they are fixed or accepted with a reason.
- **Durable batches:** work is split into checkpointed tasks, one GPU engine runs at a time, and a killed process resumes without redoing finished work.
- **Desktop UI:** a local web interface (or its own window on Windows) to import courses, create jobs, watch the queue, review issues and export. It serves only on `127.0.0.1` and loads nothing from the internet.

## Screenshots

The queue, dubbing a three-lesson course (the UI is in Brazilian Portuguese):

![Queue with three lessons being dubbed](docs/images/queue.png)

| A finished job: review points, the twelve stages and the export | Importing a course from an authorized folder |
|---|---|
| ![Job detail](docs/images/job-detail.png) | ![Library import](docs/images/library-import.png) |

These were captured with the `fake` profile on generated test videos.

## Requirements

- Windows 11 with an NVIDIA GPU. Development and benchmarks use an RTX 4070 laptop GPU. A `fake` profile runs the whole pipeline without a GPU, for testing.
- [uv](https://docs.astral.sh/uv/) (it manages Python 3.12).
- FFmpeg and FFprobe on `PATH`.
- Node.js and pnpm, to build the UI.
- The repository and the workspace outside synced folders (OneDrive, Dropbox, Google Drive).

The workspace defaults to `%LOCALAPPDATA%\BABELITH`. Use `--workspace PATH` or `BABELITH_WORKSPACE` to change it.

## Install

From a clone of the repository, in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1 -InstallMissing -Engines faster_whisper,hy_mt2,omnivoice
```

It checks the prerequisites (installing the missing ones with `winget` when you pass `-InstallMissing`), installs the core, builds the UI, installs the engine runtimes you name (`all` for every one), runs `babelith doctor` and creates the desktop shortcut (`-NoShortcut` to skip it). Without `-Engines` only the `fake` profile works.

Or step by step:

```bash
uv sync
uv run babelith doctor
```

The core installs no AI libraries and downloads no weights. Each engine has its own isolated runtime in `runtimes/<name>`, and model weights are provisioned into the workspace explicitly (see the runbooks in [`docs/runbooks/`](docs/runbooks)).

## Use it from the desktop

```bash
pnpm --dir web install   # once
pnpm --dir web build     # once, and after each update
uv run babelith desktop  # opens BABELITH in its own window
uv run babelith desktop --install-shortcut   # desktop and Start menu shortcut
uv run babelith ui       # or open it in the browser instead
```

In the app: **Library → Browse folder** imports a course, **New translation** takes a single video (browse or drag it in), the **Queue** pauses, resumes, cancels, retries and exports, and a job's page shows the review before the export and the exported files with **Open folder**.

## Use it from the terminal

Subtitles only:

```bash
uv run babelith import "D:\Courses\Painting" --recursive
uv run babelith jobs create --media <id> --source zh-CN --target pt-BR --mode subtitles --profile balanced
uv run babelith worker run --until-idle
uv run babelith jobs status <job-id>
uv run babelith export <job-id>        # SRT + VTT, original and PT-BR
```

Full dub, with a voice you are authorized to use:

```bash
uv run babelith voices add my-voice --audio ref.wav --text "<transcript>" --consent "my own voice"
uv run babelith voices calibrate my-voice
uv run babelith jobs create --media <id> --source zh-CN --target pt-BR --mode full --voice my-voice
uv run babelith worker run --until-idle
uv run babelith dub edit <job-id> <line> --text "..."   # resynthesizes only that line
uv run babelith jobs issues <job-id>
uv run babelith export <job-id>        # verified MKV + subtitles + manifest
```

Profiles: `balanced` (faster-whisper large-v3, Hy-MT2 7B nf4), `fast` (large-v3-turbo, Hy-MT2 1.8B) and `fake` (no GPU).

## Voices and consent

BABELITH never extracts or clones the speaker of the video. The dub uses a reference recording you provide, and adding it requires a consent note, which is stored with the voice. Only process media you have the right to use, and only use voices you are authorized to use.

## Models and licenses

BABELITH's code is licensed under [Apache-2.0](LICENSE). Model weights and tools are **not** part of this repository: you provision them, and each keeps its own license.

| Component | Role | License |
|---|---|---|
| faster-whisper, Whisper large-v3 / large-v3-turbo | transcription | MIT |
| Hy-MT2 1.8B / 7B (Tencent) | translation | Apache-2.0 |
| Qwen3.5 4B / 9B (GGUF) via llama.cpp | speech adaptation | Apache-2.0 (llama.cpp: MIT) |
| **OmniVoice** (k2-fsa) | default TTS | code Apache-2.0, **weights CC-BY-NC** |
| Qwen3-TTS 1.7B | alternative TTS | Apache-2.0 |
| FFmpeg | audio, mux | depends on your build |

The default dubbing engine, OmniVoice, has **non-commercial** weights: with the default profiles, the dub is for personal use only. Qwen3-TTS can be selected by profile instead.

## Documentation

- [`docs/SPEC.md`](docs/SPEC.md): the full specification (in Portuguese).
- [`docs/adr/`](docs/adr): architecture decisions, one per milestone.
- [`docs/benchmarks/`](docs/benchmarks): measured quality, speed and VRAM per milestone.
- [`docs/runbooks/`](docs/runbooks): operation and troubleshooting for each stage.

The project documentation is written in Portuguese; code, commits and this README are in English.

## Development

```bash
uv run pytest -m "ffmpeg or not ffmpeg"
uv run ruff check
uv run ruff format --check
uv run pyright
pnpm --dir web typecheck && pnpm --dir web lint && pnpm --dir web test && pnpm --dir web build
```

GPU and model tests are skipped by default and opt in with `BABELITH_GPU_TESTS=1`.

## Contributing

Issues and focused pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md) and the [changelog](CHANGELOG.md).

## License

[Apache License 2.0](LICENSE). See [`NOTICE`](NOTICE) for third-party model licenses.
