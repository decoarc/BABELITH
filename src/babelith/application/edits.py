"""Manual edits of dubbing units (ADR 0006 §6). Edit texts are lesson text: DB only."""

from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.dub_stages import utterances_per_task
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.dub.utterances import UtterancesDoc, dub_batch
from babelith.infrastructure.db.models import Job, Task, UnitEdit
from babelith.translate.units import batch_ordinal

DUB_TEXT = "dub_text"


def job_edits(session: Session, job_id: str) -> dict[str, str]:
    rows = session.scalars(
        select(UnitEdit).where(UnitEdit.job_id == job_id, UnitEdit.field == DUB_TEXT)
    ).all()
    return {r.unit_id: r.text for r in rows}


def batch_edits(
    session: Session, job: Job, task: Task, inputs: dict[str, tuple[Path, str]]
) -> dict[str, str]:
    """``dub_text`` edits of the units in ``task``'s batch (part of its fingerprint)."""
    edits = job_edits(session, job.id)
    if not edits or "utterances" not in inputs:
        return {}
    try:
        doc = UtterancesDoc.model_validate_json(inputs["utterances"][0].read_text("utf-8"))
    except (OSError, ValueError, ValidationError):
        raise BabelithError(ErrorCode.INVALID_INPUT, "utterances ilegíveis") from None
    batch = dub_batch(doc, batch_ordinal(task.unit_key), utterances_per_task(job))
    return {u.id: edits[u.id] for u in batch if u.id in edits}
