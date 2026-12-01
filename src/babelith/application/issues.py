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
