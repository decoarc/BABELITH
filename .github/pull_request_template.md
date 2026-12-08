## Summary

<!-- What changes and why. Link the issue or the ADR if there is one. -->

## Verification

- [ ] `uv run pytest -m "ffmpeg or not ffmpeg"`
- [ ] `uv run ruff check` and `uv run ruff format --check`
- [ ] `uv run pyright`
- [ ] `pnpm --dir web typecheck && pnpm --dir web lint && pnpm --dir web test` (if `web/` changed)
- [ ] GPU or long-video runs, if relevant: say which ran and which did not
