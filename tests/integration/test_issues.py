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


def _job_on_new_media(s: Session) -> Job:
    from babelith.domain.ids import new_id

    j = make_job(s, make_media(s, path=f"C:/{new_id('m')}.mp4").id)
    make_task(s, j.id, state="succeeded")
    return j


def _blocked_job(s: Session) -> tuple[Job, ReviewIssue]:
    j = _job_on_new_media(s)
    issue = open_issue(s, j.id, unit_key="fit:sen_00001", code="DUB_OVER_WINDOW",
                       severity="blocker", message="m", start_ms=1000)  # fmt: skip
    update_job_completion(s, j.id)
    assert j.state == "needs_review"
    return j, issue


def test_accept_blocker_completes_job(db_session: Session) -> None:
    from babelith.application.issues import accept_issue

    j, issue = _blocked_job(db_session)
    got = accept_issue(db_session, j.id, issue.id, "sobreposição curta, aceitável")
    assert (got.status, got.resolution) == ("accepted", "sobreposição curta, aceitável")
    assert j.state == "completed"
    j2, b2 = _blocked_job(db_session)
    open_issue(db_session, j2.id, unit_key="x", code="W", severity="warning", message="w")
    accept_issue(db_session, j2.id, b2.id, "ok")
    assert j2.state == "completed_with_warnings"
    assert accept_issue(db_session, j.id, issue.id, "outra").resolution == (
        "sobreposição curta, aceitável")  # already accepted: unchanged  # fmt: skip


def test_accept_requires_reason(db_session: Session) -> None:
    import pytest

    from babelith.application.issues import accept_issue
    from babelith.domain.errors import BabelithError, ErrorCode

    j, issue = _blocked_job(db_session)
    with pytest.raises(BabelithError) as e:
        accept_issue(db_session, j.id, issue.id, "   ")
    assert e.value.code is ErrorCode.INVALID_INPUT
    assert issue.status == "open"


def test_accept_other_jobs_issue_refused(db_session: Session) -> None:
    import pytest

    from babelith.application.issues import accept_issue
    from babelith.domain.errors import BabelithError, ErrorCode

    _, issue = _blocked_job(db_session)
    other = _job_on_new_media(db_session)
    for job_id, issue_id in ((other.id, issue.id), (other.id, "iss_nao_existe")):
        with pytest.raises(BabelithError) as e:
            accept_issue(db_session, job_id, issue_id, "motivo")
        assert e.value.code is ErrorCode.INVALID_INPUT
    assert issue.status == "open"


def test_reason_not_in_events(db_session: Session) -> None:
    from babelith.application.issues import accept_issue
    from babelith.infrastructure.db.models import JobEvent

    j, issue = _blocked_job(db_session)
    accept_issue(db_session, j.id, issue.id, "motivo secreto da aula")
    q = select(JobEvent).where(JobEvent.job_id == j.id, JobEvent.event_type == "issue_accepted")
    evs = db_session.scalars(q).all()
    assert len(evs) == 1
    payload = evs[0].payload_json
    assert "motivo" not in payload and issue.id in payload and "DUB_OVER_WINDOW" in payload
