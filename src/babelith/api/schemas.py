"""Pydantic contracts of the API v1 (exported to ``web/src/api/openapi.json``)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class WorkerOut(BaseModel):
    status: Literal["stopped", "starting", "running", "stopping", "external"]
    pid: int | None
    suspended_reason: str | None
    last_exit_code: int | None
