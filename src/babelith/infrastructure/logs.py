"""Rotating JSON-lines logging with redaction of lesson text (spec NFR-07, §15)."""

from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
from typing import Any

from babelith.domain.ids import utcnow_iso
from babelith.infrastructure.workspace import Workspace

SENSITIVE_KEYS = frozenset(
    {"text", "text_raw", "text_normalized", "translated_text", "dub_text", "segments", "prompt"}
)
_STD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {"message"}


def _placeholder(value: Any) -> str:
    if isinstance(value, str):
        return f"<redacted:{len(value)} chars>"
    if isinstance(value, (list, tuple, dict)):
        return f"<redacted:{len(value)} items>"  # pyright: ignore[reportUnknownArgumentType]
    return "<redacted>"


def redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: (_placeholder(v) if k in SENSITIVE_KEYS else redact(v))
            for k, v in obj.items()  # pyright: ignore[reportUnknownVariableType]
        }
    if isinstance(obj, (list, tuple)):
        return [redact(v) for v in obj]  # pyright: ignore[reportUnknownVariableType]
    return obj


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": utcnow_iso(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for k, v in record.__dict__.items():
            if k not in _STD_ATTRS:
                out[k] = redact(v)
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, ensure_ascii=False, default=str)


def setup_logging(ws: Workspace, level: str = "INFO") -> None:
    logger = logging.getLogger("babelith")
    logger.setLevel(level)
    target = str((ws.logs_dir / "babelith.log").resolve())
    for h in list(logger.handlers):
        if isinstance(h, RotatingFileHandler):
            if h.baseFilename == target:
                return
            logger.removeHandler(h)
            h.close()
    handler = RotatingFileHandler(target, maxBytes=10_000_000, backupCount=5, encoding="utf-8")
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    logger.propagate = False
