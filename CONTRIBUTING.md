# Contributing to BABELITH

Thanks for your interest. BABELITH is a personal project in alpha, so issues and small, focused pull requests are the most useful contributions.

## Before you start

- **Open an issue first** for anything larger than a bug fix, so we can agree on the approach.
- The source of truth is [`docs/SPEC.md`](docs/SPEC.md). A change to a contract (CLI, API, database, engine protocol) or a new decision gets an ADR in [`docs/adr/`](docs/adr) before the code changes.
- Project documentation (SPEC, ADRs, runbooks) is written in Portuguese. Code, comments, commit messages and pull requests are in English. CLI and UI messages are in Portuguese.

## Ground rules

- **Local and free to run.** No paid APIs, no cloud services, no telemetry.
- **Originals are never written.** FFmpeg is always called with an argument list, `-nostdin` and `-n`, never `-y` or a shell.
- **No lesson text in logs or events.** Use `redact()`.
- **No model weights or media in Git.** Weights are provisioned into the workspace, outside the repository.
- **Licenses.** Contributions are accepted under [Apache-2.0](LICENSE). Do not copy GPL code (for example from pyVideoTrans, which is only a reference).
- **CLI exit codes:** 0 ok, 2 invalid input, 3 dependency or engine unavailable, 4 execution failed or needs intervention, 5 conflict or incompatible state.

## Setup

```bash
uv sync
uv run babelith doctor
pnpm --dir web install
```

You need FFmpeg on `PATH`. A GPU is not needed for development: the `fake` profile runs the whole pipeline without one.

## Checks

Run these before opening a pull request and trust the exit code:

```bash
uv run pytest -m "ffmpeg or not ffmpeg"
uv run ruff check
uv run ruff format --check
uv run pyright
pnpm --dir web typecheck && pnpm --dir web lint && pnpm --dir web test && pnpm --dir web build
```

Tests marked `gpu`, `models` or `manual` are skipped by default; GPU tests opt in with `BABELITH_GPU_TESTS=1`. In the pull request, say which tests were skipped or not run instead of reporting them as passing.

## Reporting a bug

Use the bug report template and include the output of `uv run babelith doctor`. Do not paste lesson text, transcripts or private media.
