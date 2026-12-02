"""Per-utterance view of a dubbing job for ``babelith dub show`` (ADR 0006 §6).

Rows carry lesson text: they are printed to the user's terminal only, never logged.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from babelith.application.edits import job_edits, job_utterances
from babelith.application.exports import task_output
from babelith.application.jobs import get_job, job_tasks
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.states import TaskState
from babelith.dub.doc import DubDoc, DubUnit
from babelith.dub.takes import Take, TakesDoc
from babelith.infrastructure.workspace import Workspace


def _outputs(session: Session, ws: Workspace, job_id: str, stage: str, role: str) -> list[str]:
    texts: list[str] = []
    for t in job_tasks(session, job_id):
        if t.stage == stage and t.state == TaskState.succeeded:
            path = task_output(session, ws, t, role)
            if path is not None:
                try:
                    texts.append(path.read_text("utf-8"))
                except OSError:
                    raise BabelithError(ErrorCode.INVALID_OUTPUT, f"{role} ilegível") from None
    return texts


def dub_rows(
    session: Session, ws: Workspace, job_id: str, unit: str | None = None
) -> list[dict[str, Any]]:
    job = get_job(session, job_id)
    doc = job_utterances(session, ws, job)
    try:
        dubs: dict[str, DubUnit] = {
            u.id: u for raw in _outputs(session, ws, job.id, "adapt", "dub")
            for u in DubDoc.model_validate_json(raw).units
        }  # fmt: skip
        takes: dict[str, Take] = {
            k.id: k for raw in _outputs(session, ws, job.id, "tts", "takes")
            for k in TakesDoc.model_validate_json(raw).takes
        }  # fmt: skip
    except (ValueError, ValidationError):
        raise BabelithError(ErrorCode.INVALID_OUTPUT, "artefato de dublagem ilegível") from None
    edits = job_edits(session, job.id)
    utts = doc.utterances
    if unit is not None:
        utts = [u for u in utts if u.id == unit]
        if not utts:
            raise BabelithError(ErrorCode.INVALID_INPUT, f"unidade sem fala neste job: {unit}")
    rows: list[dict[str, Any]] = []
    for u in utts:
        d, k = dubs.get(u.id), takes.get(u.id)
        rows.append({
            "id": u.id, "start_ms": u.start_ms, "window_end_ms": u.window_end_ms,
            "budget_ms": u.budget_ms,
            "estimated_ms": d.estimated_ms if d else u.estimated_ms,
            "measured_ms": k.duration_ms if k and k.status == "ok" else None,
            "adaptation_status": d.adaptation_status if d else None,
            "take": k.status if k else None,
            "over_window_ms": k.over_window_ms if k else None,
            "edited": u.id in edits, "translated_text": u.translated_text,
            "dub_text": edits.get(u.id) or (d.dub_text if d else None),
        })  # fmt: skip
    return rows
