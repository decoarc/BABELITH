"""Review issues (spec §5.7, §7.1): what a person should check before trusting an output.

Messages and excerpts may contain lesson text; they live only in the local DB, never in logs
or events.
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.domain.ids import new_id, utcnow_iso
from babelith.infrastructure.db.models import ReviewIssue

Severity = Literal["info", "warning", "blocker"]


def open_issue(
    session: Session,
    job_id: str,
    *,
    unit_key: str,
    code: str,
    severity: Severity,
    message: str,
    excerpt: str | None = None,
    start_ms: int | None = None,
    end_ms: int | None = None,
) -> ReviewIssue:
    """Create the issue, or refresh the existing one with the same identity (idempotent)."""
    start_cond = (
        ReviewIssue.start_ms.is_(None) if start_ms is None else ReviewIssue.start_ms == start_ms
    )
    now = utcnow_iso()
    issue = session.scalar(
        select(ReviewIssue).where(
            ReviewIssue.job_id == job_id,
            ReviewIssue.unit_key == unit_key,
            ReviewIssue.code == code,
            start_cond,
        )
    )
    if issue is None:
        issue = ReviewIssue(
            id=new_id("iss"), job_id=job_id, unit_key=unit_key, code=code, severity=severity,
            message=message, excerpt=excerpt, start_ms=start_ms, end_ms=end_ms, status="open",
            resolution=None, created_at=now, updated_at=now,
        )  # fmt: skip
        session.add(issue)
    else:
        issue.severity, issue.message, issue.excerpt = severity, message, excerpt
        issue.end_ms, issue.updated_at = end_ms, now
    session.flush()
    return issue


def list_issues(session: Session, job_id: str, status: str | None = "open") -> list[ReviewIssue]:
    q = select(ReviewIssue).where(ReviewIssue.job_id == job_id)
    if status is not None:
        q = q.where(ReviewIssue.status == status)
    q = q.order_by(ReviewIssue.start_ms.is_(None), ReviewIssue.start_ms, ReviewIssue.code)
    return list(session.scalars(q).all())


def _open_with(session: Session, job_id: str, severity: str) -> bool:
    q = select(ReviewIssue.id).where(
        ReviewIssue.job_id == job_id,
        ReviewIssue.status == "open",
        ReviewIssue.severity == severity,
    )
    return session.scalars(q).first() is not None


def has_open_warnings(session: Session, job_id: str) -> bool:
    return _open_with(session, job_id, "warning")


def has_open_blockers(session: Session, job_id: str) -> bool:
    return _open_with(session, job_id, "blocker")


def clear_issues(session: Session, job_id: str, unit_key: str) -> int:
    """Remove the open issues of one unit before its producer recomputes them."""
    found = session.scalars(
        select(ReviewIssue).where(
            ReviewIssue.job_id == job_id,
            ReviewIssue.unit_key == unit_key,
            ReviewIssue.status == "open",
        )
    ).all()
    for issue in found:
        session.delete(issue)
    session.flush()
    return len(found)


def accept_issue(session: Session, job_id: str, issue_id: str, reason: str) -> ReviewIssue:
    """Accept one issue as a reviewed exception (ADR 0007 §5): ``status=accepted`` with the
    reason in ``resolution`` (DB and export manifest only, never in events), then recompute the
    job state. Accepting an accepted issue changes nothing."""
    from babelith.application.events import emit_event
    from babelith.application.tasks import update_job_completion
    from babelith.domain.errors import BabelithError, ErrorCode

    issue = session.get(ReviewIssue, issue_id)
    if issue is None or issue.job_id != job_id:
        raise BabelithError(ErrorCode.INVALID_INPUT, f"issue não encontrada neste job: {issue_id}")
    if issue.status == "accepted":
        return issue
    reason = reason.strip()
    if not reason:
        raise BabelithError(ErrorCode.INVALID_INPUT, "informe o motivo da aceitação (--reason)")
    issue.status, issue.resolution, issue.updated_at = "accepted", reason, utcnow_iso()
    emit_event(session, job_id, "issue_accepted", {"issue_id": issue.id, "code": issue.code})
    session.flush()
    update_job_completion(session, job_id)
    return issue
