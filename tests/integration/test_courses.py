from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from babelith.application import courses as courses_mod
from babelith.application.courses import create_course_jobs
from babelith.application.jobs import JobRequest
from babelith.config.settings import Settings
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.domain.ids import new_id, utcnow_iso
from babelith.domain.states import JobMode
from babelith.engines.contracts import EngineDescriptor
from babelith.engines.registry import load_registry
from babelith.infrastructure.db.models import Course, Job, MediaAsset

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
