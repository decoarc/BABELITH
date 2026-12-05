"""Small helpers shared by the route modules."""

from __future__ import annotations

from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from babelith.api.errors import ApiError
from babelith.api.state import ApiState


def api_state(request: Request) -> ApiState:
    return request.app.state.api


def require[M](session: Session, model: type[M], obj_id: str, what: str) -> M:
    """The row or 404 (the application layer answers INVALID_INPUT for unknown ids)."""
    obj: Any = session.get(model, obj_id)
    if obj is None:
        raise ApiError(404, "NOT_FOUND", f"{what} não encontrado: {obj_id}")
    return obj
