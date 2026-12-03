"""Manual edits of dubbing units (ADR 0006 §6). Edit texts are lesson text: DB only."""

from __future__ import annotations

from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.events import emit_event
from babelith.application.expansion import units_per_task
from babelith.application.exports import task_output
from babelith.application.jobs import JobConflict, get_job, job_tasks
from babelith.application.planning import is_dub_mode
from babelith.application.tasks import reset_tasks
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import utcnow_iso
from babelith.domain.states import DesiredState, JobState, TaskState
from babelith.dub.utterances import UtterancesDoc, dub_batch
from babelith.infrastructure.db.models import FitBudget, Job, Task, UnitEdit
from babelith.infrastructure.workspace import Workspace
from babelith.translate.units import batch_ordinal, batch_unit_key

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
    batch = dub_batch(doc, batch_ordinal(task.unit_key), units_per_task(job, "utterances"))
    return {u.id: edits[u.id] for u in batch if u.id in edits}


def job_fit_budgets(session: Session, job_id: str) -> dict[str, dict[str, int]]:
    """Reduced budgets of the automatic re-fit rounds (ADR 0007 §3), by utterance id."""
    rows = session.scalars(select(FitBudget).where(FitBudget.job_id == job_id)).all()
    return {r.unit_id: {"budget_ms": r.budget_ms, "round": r.round} for r in rows}


def batch_fit_budgets(
    session: Session, job: Job, task: Task, inputs: dict[str, tuple[Path, str]]
) -> dict[str, dict[str, int]]:
    """Re-fit budgets of the units in ``task``'s batch (part of its fingerprint)."""
    budgets = job_fit_budgets(session, job.id)
    if not budgets or "utterances" not in inputs:
        return {}
    try:
        doc = UtterancesDoc.model_validate_json(inputs["utterances"][0].read_text("utf-8"))
    except (OSError, ValueError, ValidationError):
        raise BabelithError(ErrorCode.INVALID_INPUT, "utterances ilegíveis") from None
    batch = dub_batch(doc, batch_ordinal(task.unit_key), units_per_task(job, "utterances"))
    return {u.id: budgets[u.id] for u in batch if u.id in budgets}


def job_utterances(session: Session, ws: Workspace, job: Job) -> UtterancesDoc:
    plan = next((t for t in job_tasks(session, job.id) if t.stage == "plan_utterances"), None)
    if plan is None or plan.state != TaskState.succeeded:
        raise JobConflict("o plano de falas ainda não foi concluído: rode o worker")
    path = task_output(session, ws, plan, "utterances")
    try:
        if path is None:
            raise OSError("utterances ausentes")
        return UtterancesDoc.model_validate_json(path.read_text("utf-8"))
    except (OSError, ValueError, ValidationError):
        raise BabelithError(ErrorCode.INVALID_OUTPUT, "utterances ilegíveis") from None


def apply_dub_edit(
    session: Session, ws: Workspace, job_id: str, unit_id: str, text: str | None
) -> list[str]:
    """Set (``text``) or drop (``None``) the manual dub text of one utterance; its ``adapt`` and
    ``tts`` batches, ``fit`` and ``mix`` (or a legacy ``build_dub_preview``) go back to pending
    (only that take is synthesized again: the others hit the caches). The utterance's re-fit
    budget is dropped: a new text starts from the planned budget. Returns the reset task ids."""
    job = get_job(session, job_id)
    if not is_dub_mode(job.mode):
        raise BabelithError(ErrorCode.INVALID_INPUT, "este job não tem dublagem (modo legendas)")
    if job.state in (JobState.cancelling, JobState.cancelled):
        raise JobConflict(f"job em {job.state}: retome-o antes de editar")
    tasks = job_tasks(session, job.id)
    if any(t.state == TaskState.running for t in tasks):
        raise JobConflict("o job está em execução: aguarde o worker ou pause o job")
    doc = job_utterances(session, ws, job)
    ids = [u.id for u in doc.utterances]
    if unit_id not in ids:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"unidade sem fala neste job: {unit_id}")
    if text is not None:
        text = text.strip()
        if not text:
            raise BabelithError(ErrorCode.INVALID_INPUT, "o texto da fala está vazio")
    row = session.scalar(
        select(UnitEdit).where(
            UnitEdit.job_id == job.id, UnitEdit.unit_id == unit_id, UnitEdit.field == DUB_TEXT
        )
    )
    if text is None:
        if row is not None:
            session.delete(row)
    elif row is None:
        session.add(UnitEdit(job_id=job.id, unit_id=unit_id, field=DUB_TEXT, text=text,
                             created_at=utcnow_iso()))  # fmt: skip
    else:
        row.text, row.created_at = text, utcnow_iso()
    budget = session.scalar(
        select(FitBudget).where(FitBudget.job_id == job.id, FitBudget.unit_id == unit_id)
    )
    if budget is not None:
        session.delete(budget)
    key = batch_unit_key(ids.index(unit_id) // units_per_task(job, "utterances"))
    reset = [t for t in tasks
             if (t.stage in ("adapt", "tts") and t.unit_key == key)
             or t.stage in ("build_dub_preview", "fit", "mix")]  # fmt: skip
    reset_tasks(session, reset)
    if job.state not in (JobState.paused, JobState.pausing):
        job.state = JobState.queued
        job.desired_state = DesiredState.active
    job.updated_at = utcnow_iso()
    emit_event(session, job.id, "dub_edited",
               {"unit_id": unit_id, "reset": text is None, "tasks": len(reset)})  # fmt: skip
    session.flush()
    return [t.id for t in reset]
