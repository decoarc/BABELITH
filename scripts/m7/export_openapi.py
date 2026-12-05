"""Write the API v1 OpenAPI schema to web/src/api/openapi.json (ADR 0009 §3).

Usage: uv run python scripts/m7/export_openapi.py [--check]
--check exits 1 when the committed file differs from the generated schema.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "web" / "src" / "api" / "openapi.json"


def generate() -> str:
    from babelith.api.app import create_app
    from babelith.api.state import build_state
    from babelith.application.context import open_context

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:  # log file stays open
        state = build_state(open_context(Path(tmp) / "ws"), port=8765)
        try:
            schema = create_app(state).openapi()
        finally:
            state.close()
    return json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    text = generate()
    if "--check" in argv:
        current = OUT.read_text("utf-8") if OUT.is_file() else ""
        if current != text:
            print(f"{OUT} desatualizado; rode scripts/m7/export_openapi.py", file=sys.stderr)
            return 1
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, "utf-8", newline="\n")
    print(f"gravado {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
