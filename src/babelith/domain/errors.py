"""Typed error codes shared by engines, services and the CLI (spec §6.3, §5.1)."""

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    UNSUPPORTED_LANGUAGE = "UNSUPPORTED_LANGUAGE"
    MODEL_NOT_INSTALLED = "MODEL_NOT_INSTALLED"
    ENGINE_INCOMPATIBLE = "ENGINE_INCOMPATIBLE"
    INVALID_INPUT = "INVALID_INPUT"
    OOM = "OOM"
    TIMEOUT = "TIMEOUT"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    DISK_FULL = "DISK_FULL"
    CANCELLED = "CANCELLED"
    UNKNOWN = "UNKNOWN"
    NO_AUDIO_STREAM = "NO_AUDIO_STREAM"


_RETRYABLE = frozenset({ErrorCode.TIMEOUT, ErrorCode.OOM, ErrorCode.UNKNOWN})


def is_retryable(code: ErrorCode) -> bool:
    return code in _RETRYABLE


class BabelithError(Exception):
    def __init__(
        self, code: ErrorCode, message: str, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details: dict[str, Any] = dict(details or {})
