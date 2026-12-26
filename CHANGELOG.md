# Changelog

All notable changes to BABELITH. The project is built in milestones (`docs/SPEC.md`, §13); each one has an ADR in [`docs/adr/`](docs/adr) and measured evidence in [`docs/benchmarks/`](docs/benchmarks).

"Real GPU gate pending" means the automated checks passed, but the acceptance run on real hardware (long video, GPU, network off) has not been run yet.

## [Unreleased]

### Added

- `scripts/install.ps1`: one-step install on Windows. Checks and optionally installs the prerequisites with `winget`, installs the core, builds the UI, installs the chosen engine runtimes, runs `babelith doctor` and creates the desktop shortcut. It downloads no model weights.

### Changed

- **Speech adaptation** uses the new `adaptation_v3` prompt in every profile: one short plain-text call per utterance that does not fit, with the target given in words. With the batch prompt `adaptation_v2`, Qwen3.5-9B copied the translation back for 11 of the 12 utterances that needed shortening in the M5 gate; with `adaptation_v3`, 15 of the 17 utterances that needed shortening fit and the sped-up speech warnings dropped from 8 to 2 (ADR 0006 amendment, `docs/benchmarks/M5.md`).
- **Desktop UI**: flatter, quieter layout. Sections drop their cards, the dashboard leads with recent jobs, stage progress is one strip and technical details fold away on the job page.

### Fixed

- **Scheduler**: an engine batch now runs at least one task before yielding to another batch. With a very short occupancy limit, or the coarse Windows clock, two batches could hand the turn back and forth without either making progress, and the order of work depended on timing.
- **M5 gate**: the loudness check finds the dub stream by its title instead of assuming it is the second audio stream. Since the dub became the first (default) audio stream, the gate had been measuring the original audio and failing a correctly normalized export.
- **M7a UI gate**: the end-to-end spec uses the current label of the stop button (**Parar processamento**).
- **Speech adaptation**: each LLM answer is capped at 160 tokens per utterance (at least 512). A runaway model used to fill the whole 8192-token context, about 3 minutes per call, before the batch failed. An answer cut by the cap is reported as `ADAPTATION_FAILED (TRUNCATED)` instead of a generic `STRUCTURE` error.
- **CLI**: output is written as UTF-8 when Python picked a legacy code page (output piped or redirected on Windows, Git Bash), so course and file names in Chinese no longer raise `UnicodeEncodeError`.

## [0.1.0] — 2026-12-08

First tagged release: subtitles, dubbing, MKV export, batch processing and a desktop UI, all local.

### Added

- **Desktop app** (`babelith desktop`): the UI in its own WebView2 window on Windows, with a native folder picker, drag-and-drop of a single video in **New translation**, exported files listed on the job page and **Open folder**.
- **M7a — local UI** ([ADR 0009](docs/adr/0009-m7-local-ui.md)): `babelith ui` serves a React app on `127.0.0.1` only (FastAPI, cookie session, live events over SSE). Screens: Dashboard, Library (authorized folders, import), New job, Queue (pause, resume, cancel, retry, export) and job detail with issue review. Windows shortcut. The real end-to-end UI gate passed with the `fake` profile.
- **M6 — batch and resilience** ([ADR 0008](docs/adr/0008-m6-batch-resilience.md)): course import from folders, priorities, pause/resume/cancel/retry, recovery after a killed worker, disk quotas, structural QA and a confirmed cache GC. Real GPU gate pending.
- **M5 — fit, mix and MKV export** ([ADR 0007](docs/adr/0007-m5-fit-mix-export.md)): each dubbed line is fitted to its original timing, the dub track is loudness-normalized (−16 LUFS) and exported in a verified MKV with copied video, original audio, the PT-BR dub as the default track and subtitles, plus a manifest. Exceptions are accepted with `jobs accept`. Real GPU gate pending.
- **M4 — PT-BR dubbing** ([ADR 0006](docs/adr/0006-m4-dubbing.md)): voice profiles with recorded consent and speech-rate calibration, speech adaptation by a local LLM (llama.cpp), TTS per utterance with OmniVoice by default, and selective re-synthesis of an edited line. Real GPU gate pending.
- **M3 — contextual translation** ([ADR 0005](docs/adr/0005-m3-translation.md)): EN/ZH → PT-BR with Hy-MT2, glossaries and context; original and PT-BR subtitles exported as SRT and VTT. Real GPU gate pending.
- **M2 — robust transcription** ([ADR 0004](docs/adr/0004-m2-asr-pipeline.md)): chunk planning, VAD, faster-whisper, merge with checkpoints and recovery, a persistent engine runtime and guards against hallucination loops. Real GPU gate pending.
- **M1 — foundation** ([ADR 0001](docs/adr/0001-m1-layout.md), [0002](docs/adr/0002-cli-exit-codes.md), [0003](docs/adr/0003-m1-scheduler-scope.md)): Python core, CLI with stable exit codes, SQLite with migrations, media import and probe, workspace, engine protocols, a single-worker scheduler and a supervisor for isolated engine runtimes (Job Objects, watchdog).
- **M0 — feasibility** ([report](docs/benchmarks/M0.md)): build-vs-integrate evaluation, a short ASR → translation → TTS → mux proof on real samples in both languages, and the model and license survey.
- Apache-2.0 license ([ADR 0010](docs/adr/0010-repository-license.md)), English README, CI, issue templates and contribution guide.
