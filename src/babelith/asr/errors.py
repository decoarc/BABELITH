"""Error formatting that never leaks lesson text."""

from __future__ import annotations

from pydantic import ValidationError


def validation_summary(e: ValidationError, limit: int = 5) -> str:
    """Error locations and types only: pydantic's message embeds input values (lesson text)."""
    parts = [
        f"{'.'.join(str(x) for x in err['loc']) or '<raiz>'}: {err['type']}"
        for err in e.errors(include_input=False, include_url=False)[:limit]
    ]
    return "; ".join(parts) + (f" (+{e.error_count() - limit})" if e.error_count() > limit else "")
