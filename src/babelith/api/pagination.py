"""Opaque cursors (base64url of a JSON key) and the page envelope."""

from __future__ import annotations

import base64
import binascii
import json
from typing import Any, cast

from fastapi import Query
from pydantic import BaseModel

from babelith.api.errors import ApiError

DEFAULT_LIMIT = 50
MAX_LIMIT = 200

LimitQuery = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None


def encode_cursor(key: tuple[Any, ...]) -> str:
    raw = json.dumps(list(key), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[Any, ...]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        data: Any = json.loads(raw.decode("utf-8"))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise ApiError(400, "BAD_CURSOR", "cursor inválido") from None
    if not isinstance(data, list):
        raise ApiError(400, "BAD_CURSOR", "cursor inválido")
    return tuple(cast(list[Any], data))
