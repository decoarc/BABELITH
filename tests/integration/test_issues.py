from fixtures.db import make_job, make_media, make_task
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from babelith.application.issues import clear_issues, has_open_warnings, list_issues, open_issue
from babelith.application.tasks import update_job_completion
from babelith.infrastructure.db.models import Job, ReviewIssue


def _done_job(s: Session) -> Job:
    j = make_job(s, make_media(s).id)
    make_task(s, j.id, state="succeeded")
    return j


def test_open_issue_is_idempotent(db_session: Session) -> None:
    j = _done_job(db_session)
    for _ in range(2):
        open_issue(db_session, j.id, unit_key="transcript", code="ASR_SUSPECT_HALLUCINATION",
                   severity="warning", message="laço", excerpt="嗯嗯嗯", start_ms=1000)  # fmt: skip
    open_issue(db_session, j.id, unit_key="transcript", code="LANGUAGE_UNCERTAIN",
               severity="warning", message="idioma")  # fmt: skip
    open_issue(db_session, j.id, unit_key="transcript", code="LANGUAGE_UNCERTAIN",
               severity="warning", message="idioma 2")  # fmt: skip
    assert db_session.scalar(select(func.count()).select_from(ReviewIssue)) == 2
    msgs = {i.code: i.message for i in list_issues(db_session, j.id)}
    assert msgs["LANGUAGE_UNCERTAIN"] == "idioma 2"


def test_job_completed_with_warnings_when_open_warning(db_session: Session) -> None:
    j = _done_job(db_session)
    open_issue(db_session, j.id, unit_key="transcript", code="X", severity="warning", message="m")
    assert has_open_warnings(db_session, j.id)
    update_job_completion(db_session, j.id)
    assert j.state == "completed_with_warnings"


def test_job_needs_review_when_open_blocker(db_session: Session) -> None:
    j = _done_job(db_session)
    open_issue(db_session, j.id, unit_key="transcript", code="X", severity="blocker", message="m")
    update_job_completion(db_session, j.id)
    assert j.state == "needs_review"


def test_job_completed_when_only_info(db_session: Session) -> None:
    j = _done_job(db_session)
    open_issue(db_session, j.id, unit_key="transcript", code="X", severity="info", message="m")
    update_job_completion(db_session, j.id)
    assert j.state == "completed"


def test_clear_issues_scoped_to_unit(db_session: Session) -> None:
    j = _done_job(db_session)
    open_issue(db_session, j.id, unit_key="transcript", code="X", severity="warning", message="m")
    open_issue(db_session, j.id, unit_key="chunk:0001", code="X", severity="warning", message="m")
    assert clear_issues(db_session, j.id, "transcript") == 1
    assert [i.unit_key for i in list_issues(db_session, j.id)] == ["chunk:0001"]
