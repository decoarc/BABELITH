"""Persisted job events (spec §7.1 JobEvent); payloads are always redacted."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from babelith.domain.ids import utcnow_iso
from babelith.infrastructure.db.models import JobEvent
from babelith.infrastructure.logs import redact


def emit_event(
    session: Session,
    job_id: str,
    event_type: str,
    payload: dict[str, Any],
    task_id: str | None = None,
) -> JobEvent:
    ev = JobEvent(
        job_id=job_id,
        task_id=task_id,
        event_type=event_type,
        payload_json=json.dumps(redact(payload), ensure_ascii=False, default=str),
        created_at=utcnow_iso(),
    )
    session.add(ev)
    session.flush()
    return ev
