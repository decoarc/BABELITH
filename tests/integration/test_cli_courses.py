import json
from pathlib import Path

from fixtures.db import make_job, make_media
from typer.testing import CliRunner

from babelith.cli import app
from babelith.cli.common import open_context
from babelith.domain.ids import new_id, utcnow_iso
from babelith.infrastructure.db.models import Course


def _ws(tmp_path: Path, job_state: str | None = "completed") -> tuple[Path, str, str | None]:
    ws = tmp_path / "ws 明"
    ctx = open_context(ws)
    with ctx.session() as s:
        course = Course(id=new_id("crs"), title="pintura 明", source_root="C:/c",
                        created_at=utcnow_iso())  # fmt: skip
        s.add(course)
        s.flush()
        m = make_media(s, path="C:/c/01 aula.mp4")
        m.course_id = course.id
        job_id = None
        if job_state is not None:
            job = make_job(s, m.id)
            job.state = job_state
            job_id = job.id
        cid = course.id
    ctx.db.dispose()
    return ws, cid, job_id


def _run(ws: Path, *args: str) -> tuple[int, str]:
    r = CliRunner().invoke(app, ["--workspace", str(ws), *args])
    return r.exit_code, r.output


def test_courses_list_and_status(tmp_path: Path) -> None:
    ws, cid, job_id = _ws(tmp_path)
    code, out = _run(ws, "courses", "list", "--json")
    assert code == 0 and json.loads(out)[0]["id"] == cid, out
    code, out = _run(ws, "courses", "status", cid, "--json")
    assert code == 0, out
    data = json.loads(out)
    assert data["counts"]["ready"] == 1 and data["rows"][0]["job_id"] == job_id
    assert data["problems"] == []
    code, out = _run(ws, "courses", "status", cid)
    assert code == 0 and "01 aula.mp4" in out and "prontos=1" in out, out


def test_courses_status_exit_codes(tmp_path: Path) -> None:
    ws, cid, _ = _ws(tmp_path, job_state="running")  # running with no tasks: stuck
    code, out = _run(ws, "courses", "status", cid)
    assert code == 4 and "JOB_STUCK" in out, out
    code, out = _run(ws, "courses", "status", "crs_missing")
    assert code == 2, out
