"""Versioned JSONL protocol between the supervisor and persistent engine runtimes (spec §6.3)."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

PROTOCOL_VERSION = 1

MessageType = Literal[
    "load", "ready", "request", "result", "progress", "error", "heartbeat", "shutdown"
]


class ProtocolError(Exception):
    def __init__(self, reason: str, line: bytes) -> None:
        self.reason = reason
        self.line_preview = line[:200].decode("utf-8", "replace")
        super().__init__(f"{reason}: {self.line_preview!r}")


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")

    protocol_version: Literal[1]
    request_id: str | None
    type: MessageType
    payload: dict[str, Any]


def encode(msg: Message) -> bytes:
    return (json.dumps(msg.model_dump(), ensure_ascii=False) + "\n").encode("utf-8")


def decode(line: bytes) -> Message:
    if not line.endswith(b"\n"):
        raise ProtocolError("linha sem terminador", line)
    try:
        data = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ProtocolError("linha não-JSON no canal", line) from None
    try:
        return Message.model_validate(data)
    except ValidationError:
        raise ProtocolError("mensagem inválida", line) from None
