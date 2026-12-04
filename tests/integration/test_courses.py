from pathlib import Path

import pytest
from fixtures.db import make_job, make_task
from sqlalchemy.orm import Session

from babelith.application import courses as courses_mod
from babelith.application.courses import course_status, create_course_jobs, list_courses
from babelith.application.issues import open_issue
from babelith.application.jobs import JobRequest
from babelith.config.settings import Settings
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import new_id, utcnow_iso
from babelith.domain.states import JobMode
from babelith.engines.contracts import EngineDescriptor
from babelith.engines.registry import load_registry
from babelith.infrastructure.db.models import Course, Job, MediaAsset
from babelith.infrastructure.workspace import Workspace

REPO = Path(__file__).resolve().parents[2]
PROFILES = REPO / "config" / "profiles"
ROOT = "C:/cursos/pintura 明"


@pytest.fixture
def registry() -> dict[str, EngineDescriptor]:
    return load_registry(REPO / "config" / "engines.yaml")


def make_course(s: Session, names: list[str]) -> str:
    course = Course(id=new_id("crs"), title="pintura", source_root=ROOT, created_at=utcnow_iso())
    s.add(course)
    s.flush()
    for n in names:
        add_media(s, course.id, n)
    return course.id


def add_media(s: Session, course_id: str, name: str) -> MediaAsset:
    m = MediaAsset(
        id=new_id("med"), course_id=course_id, canonical_path=f"{ROOT}/{name}",
        sha256=new_id("sha").ljust(64, "0")[:64], size=1, mtime_ns=1, probe_json="{}",
        duration_ms=60_000, audio_stream_index=1, created_at=utcnow_iso(),
    )  # fmt: skip
    s.add(m)
    s.flush()
    return m


TEMPLATE = JobRequest("", "en", "pt-BR", JobMode.subtitles, "fake", None)


def run(
    s: Session, reg: dict[str, EngineDescriptor], course_id: str, template: JobRequest = TEMPLATE
):  # noqa: ANN201
    return create_course_jobs(s, course_id, template, PROFILES, reg, Settings(),
                              models_root=None, voices_dir=None, commit=s.flush)  # fmt: skip


def test_create_course_jobs_in_natural_order(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    cid = make_course(db_session, ["10.mp4", "2.mp4", "módulo 1/1.mp4", "1.mp4"])
    items = run(db_session, registry, cid)
    assert [i.path for i in items] == ["1.mp4", "2.mp4", "10.mp4", "módulo 1/1.mp4"]
    assert {i.status for i in items} == {"created"}
    seqs = [db_session.get(Job, i.job_id).seq for i in items]  # type: ignore[union-attr]
    assert seqs == sorted(seqs)


def test_rerun_creates_only_new_media(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    cid = make_course(db_session, ["1.mp4", "2.mp4"])
    first = run(db_session, registry, cid)
    add_media(db_session, cid, "3.mp4")
    second = run(db_session, registry, cid)
    assert [i.status for i in second] == ["existing", "existing", "created"]
    assert [i.job_id for i in second[:2]] == [i.job_id for i in first]


def test_one_media_failing_does_not_abort(
    db_session: Session, registry: dict[str, EngineDescriptor], monkeypatch: pytest.MonkeyPatch
) -> None:
    cid = make_course(db_session, ["1.mp4", "2.mp4", "3.mp4"])
    real = courses_mod.create_job
    bad = db_session.query(MediaAsset).filter(MediaAsset.canonical_path.endswith("/2.mp4")).one()

    def flaky(session, req, *a, **kw):  # noqa: ANN001, ANN002, ANN003, ANN202
        if req.media_id == bad.id:
            raise BabelithError(ErrorCode.UNSUPPORTED_LANGUAGE, "idioma não suportado")
        return real(session, req, *a, **kw)

    monkeypatch.setattr(courses_mod, "create_job", flaky)
    items = run(db_session, registry, cid)
    assert [i.status for i in items] == ["created", "failed", "created"]
    assert items[1].error_code == "UNSUPPORTED_LANGUAGE" and items[1].job_id is None


def test_unknown_course_is_invalid_input(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    with pytest.raises(BabelithError) as e:
        run(db_session, registry, "crs_missing")
    assert e.value.code == ErrorCode.INVALID_INPUT


def test_invalid_template_fails_before_any_job(
    db_session: Session, registry: dict[str, EngineDescriptor]
) -> None:
    from dataclasses import replace

    cid = make_course(db_session, ["1.mp4"])
    with pytest.raises(BabelithError):
        run(db_session, registry, cid, replace(TEMPLATE, target_locale="xx-invalid-!!"))
    assert db_session.query(Job).count() == 0


# ---------------------------------------------------------------- course report (Task 6)

SENTINEL = "TEXTO SECRETO DA AULA"


def _job_for(s: Session, media: MediaAsset, state: str, mode: str = "subtitles") -> Job:
    job = make_job(s, media.id)
    job.state, job.mode = state, mode
    s.flush()
    return job


def _media_of(s: Session, cid: str) -> list[MediaAsset]:
    return courses_mod.course_media(s, cid)


def test_course_status_counts_and_rows(db_session: Session, ws: Workspace) -> None:
    cid = make_course(db_session, ["3 c.mp4", "1 a.mp4", "2 b.mp4"])
    m1, m2, _m3 = _media_of(db_session, cid)
    _job_for(db_session, m1, "completed")
    review = _job_for(db_session, m2, "needs_review")
    open_issue(db_session, review.id, unit_key="u1", code="DUB_OVER_WINDOW", severity="blocker",
               message="fala longa", excerpt=SENTINEL, start_ms=0, end_ms=10)  # fmt: skip
    rep = course_status(db_session, ws, cid)
    assert [r.path for r in rep.rows] == ["1 a.mp4", "2 b.mp4", "3 c.mp4"]
    assert rep.counts == {"ready": 1, "review": 1, "failed": 0, "cancelled": 0, "active": 0,
                          "no_job": 1}  # fmt: skip
    assert [r.export_ready for r in rep.rows] == [True, False, False]
    assert rep.rows[1].blockers_open == 1 and rep.rows[2].job_id is None
    assert rep.total_duration_ms == 180_000 and rep.problems == []


def test_newest_job_is_the_row(db_session: Session, ws: Workspace) -> None:
    cid = make_course(db_session, ["1.mp4"])
    (m,) = _media_of(db_session, cid)
    _job_for(db_session, m, "failed")
    newer = _job_for(db_session, m, "completed")
    assert course_status(db_session, ws, cid).rows[0].job_id == newer.id


def test_detects_each_problem(db_session: Session, ws: Workspace) -> None:
    cid = make_course(db_session, ["1.mp4", "2.mp4", "3.mp4", "4.mp4"])
    m1, m2, m3, m4 = _media_of(db_session, cid)
    stuck = _job_for(db_session, m1, "queued")
    make_task(db_session, stuck.id, stage="asr", state="blocked")
    unfinished = _job_for(db_session, m2, "completed")
    make_task(db_session, unfinished.id, stage="asr", state="failed")
    missing = _job_for(db_session, m3, "completed")
    make_task(db_session, missing.id, stage="asr", state="succeeded")  # no output row
    dub = _job_for(db_session, m4, "completed", mode="full")
    make_task(db_session, dub.id, stage="mix", state="pending")
    rep = course_status(db_session, ws, cid)
    got = sorted((p.job_id, p.code) for p in rep.problems)
    assert got == sorted([
        (stuck.id, "JOB_STUCK"), (unfinished.id, "COMPLETED_WITH_UNFINISHED_TASK"),
        (missing.id, "OUTPUT_MISSING"), (dub.id, "COMPLETED_WITH_UNFINISHED_TASK"),
        (dub.id, "DUB_INCOMPLETE"),
    ])  # fmt: skip


def test_report_never_contains_lesson_text(db_session: Session, ws: Workspace) -> None:
    import json
    from dataclasses import asdict

    cid = make_course(db_session, ["1.mp4"])
    (m,) = _media_of(db_session, cid)
    job = _job_for(db_session, m, "needs_review")
    job.last_error = SENTINEL
    open_issue(db_session, job.id, unit_key="u1", code="X", severity="blocker",
               message=SENTINEL, excerpt=SENTINEL, start_ms=0, end_ms=1)  # fmt: skip
    rep = course_status(db_session, ws, cid)
    assert SENTINEL not in json.dumps(asdict(rep), ensure_ascii=False)


def test_list_courses(db_session: Session) -> None:
    cid = make_course(db_session, ["1.mp4", "2.mp4"])
    rows = list_courses(db_session)
    assert rows == [{"id": cid, "title": "pintura", "media": 2, "jobs": 0}]
