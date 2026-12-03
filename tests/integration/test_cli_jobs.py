import json
from pathlib import Path

from fixtures.db import make_media
from typer.testing import CliRunner

from babelith.application.issues import open_issue
from babelith.cli import app
from babelith.cli.common import open_context


def _ws_with_media(tmp_path: Path) -> tuple[Path, str]:
    ws = tmp_path / "ws 明"
    ctx = open_context(ws)
    with ctx.session() as s:
        mid = make_media(s).id
    ctx.db.dispose()
    return ws, mid


def _run(ws: Path, *args: str) -> tuple[int, str]:
    r = CliRunner().invoke(app, ["--workspace", str(ws), *args])
    return r.exit_code, r.output


def test_cli_jobs_flow(tmp_path: Path) -> None:
    ws, mid = _ws_with_media(tmp_path)
    create = ["jobs", "create", "--media", mid, "--target", "pt-BR", "--profile", "fake",
              "--idempotency-key", "k1", "--json"]  # fmt: skip
    code, out = _run(ws, *create)
    assert code == 0, out
    job = json.loads(out)
    assert job["created"] is True and job["id"].startswith("job_")
    code, out = _run(ws, *create)
    assert code == 0 and json.loads(out)["id"] == job["id"] and json.loads(out)["created"] is False
    code, out = _run(ws, "jobs", "create", "--media", mid, "--target", "en", "--profile", "fake",
                     "--idempotency-key", "k1")  # fmt: skip
    assert code == 5 and "idempotência" in out
    code, out = _run(ws, "jobs", "status", job["id"], "--json")
    assert code == 0 and json.loads(out)["state"] == "queued"
    code, out = _run(ws, "jobs", "list", "--json")
    assert code == 0 and [j["id"] for j in json.loads(out)] == [job["id"]]
    assert _run(ws, "jobs", "pause", job["id"])[0] == 0
    assert _run(ws, "jobs", "pause", job["id"])[0] == 0  # já pausado: idempotente
    assert _run(ws, "jobs", "resume", job["id"])[0] == 0
    assert _run(ws, "jobs", "retry", job["id"])[0] == 5  # não está failed
    assert _run(ws, "jobs", "cancel", job["id"])[0] == 0
    assert _run(ws, "jobs", "cancel", job["id"])[0] == 5


def _job_with_issue(tmp_path: Path) -> tuple[Path, str]:
    ws, mid = _ws_with_media(tmp_path)
    code, out = _run(ws, "jobs", "create", "--media", mid, "--source", "zh-CN", "--target",
                     "pt-BR", "--profile", "fake", "--json")  # fmt: skip
    assert code == 0, out
    job_id = json.loads(out)["id"]
    ctx = open_context(ws)
    with ctx.session() as s:
        open_issue(s, job_id, unit_key="transcript", code="ASR_SUSPECT_HALLUCINATION",
                   severity="warning", message="possível alucinação (REPEAT)",
                   excerpt="嗯嗯嗯", start_ms=3_723_400, end_ms=3_725_000)  # fmt: skip
    ctx.db.dispose()
    return ws, job_id


def test_jobs_issues_lists_open_issues_json(tmp_path: Path) -> None:
    ws, job_id = _job_with_issue(tmp_path)
    code, out = _run(ws, "jobs", "issues", job_id, "--json")
    assert code == 0, out
    (iss,) = json.loads(out)
    assert iss["code"] == "ASR_SUSPECT_HALLUCINATION" and iss["severity"] == "warning"
    assert iss["start_ms"] == 3_723_400 and iss["excerpt"] == "嗯嗯嗯"
    code, out = _run(ws, "jobs", "issues", job_id)
    assert code == 0 and "01:02:03" in out and "ASR_SUSPECT_HALLUCINATION" in out
    assert _run(ws, "jobs", "issues", "job_nope")[0] == 2


def test_status_reports_chunks_and_open_issues(tmp_path: Path) -> None:
    ws, job_id = _job_with_issue(tmp_path)
    code, out = _run(ws, "jobs", "status", job_id, "--json")
    st = json.loads(out)
    assert code == 0 and st["issues_open"] == 1
    assert st["chunks"] == {"total": 0, "succeeded": 0, "running": 0, "failed": 0}
    assert st["outputs"] == {}


def test_export_before_subtitles_conflict(tmp_path: Path) -> None:
    ws, job_id = _job_with_issue(tmp_path)
    for fmt in ("srt", "vtt", "all"):
        code, out = _run(ws, "export", job_id, "--format", fmt)
        assert code == 5 and "legendas ainda não concluídas" in out
    code, out = _run(ws, "export", job_id, "--format", "ass")
    assert code == 2 and "não suportado" in out


def test_cli_jobs_errors(tmp_path: Path) -> None:
    ws, mid = _ws_with_media(tmp_path)
    code, out = _run(ws, "jobs", "create", "--media", mid, "--target", "pt-BR",
                     "--profile", "balanced")  # fmt: skip
    assert code == 3 and "MODEL_NOT_INSTALLED" in out
    assert _run(ws, "jobs", "create", "--media", "med_x", "--target", "pt-BR")[0] == 2
    assert _run(ws, "jobs", "create", "--media", mid, "--target", "xx-yy-zz-ww")[0] == 2
    assert _run(ws, "jobs", "create", "--media", mid, "--target", "pt-BR", "--mode", "nope")[0] == 2
    assert _run(ws, "jobs", "status", "job_nope")[0] == 2


def test_create_with_unsupported_language_exit2(tmp_path: Path) -> None:
    ws, mid = _ws_with_media(tmp_path)
    code, out = _run(ws, "jobs", "create", "--media", mid, "--source", "ja", "--target", "pt-BR")
    assert code == 2 and "UNSUPPORTED_LANGUAGE" in out
    code, out = _run(ws, "jobs", "create", "--media", mid, "--source", "en", "--target", "pt-BR",
                     "--glossary", "none", "--json")  # fmt: skip
    assert code == 0, out


def test_jobs_accept_exit_codes(tmp_path: Path) -> None:
    ws, job_id = _job_with_issue(tmp_path)
    (iss,) = json.loads(_run(ws, "jobs", "issues", job_id, "--json")[1])
    assert _run(ws, "jobs", "accept", job_id, "iss_nope", "--reason", "x")[0] == 2
    assert _run(ws, "jobs", "accept", job_id, iss["id"], "--reason", "  ")[0] == 2
    code, out = _run(ws, "jobs", "accept", job_id, iss["id"], "--reason", "revisado à mão")
    assert code == 0 and out.startswith(f"{job_id}: "), out
    assert json.loads(_run(ws, "jobs", "issues", job_id, "--json")[1]) == []
    (acc,) = json.loads(_run(ws, "jobs", "issues", job_id, "--all", "--json")[1])
    assert (acc["status"], acc["resolution"]) == ("accepted", "revisado à mão")


def test_jobs_priority_command(tmp_path: Path) -> None:
    ws, mid = _ws_with_media(tmp_path)
    code, out = _run(ws, "jobs", "create", "--media", mid, "--target", "pt-BR", "--profile",
                     "fake", "--priority", "3", "--json")  # fmt: skip
    assert code == 0, out
    job_id = json.loads(out)["id"]
    code, out = _run(ws, "jobs", "priority", job_id, "7", "--json")
    assert code == 0, out
    assert json.loads(out) == {"id": job_id, "priority": 7}
    code, out = _run(ws, "jobs", "priority", job_id, "500")
    assert code == 2, out
    code, out = _run(ws, "jobs", "priority", "job_missing", "1")
    assert code == 2, out
    code, out = _run(ws, "jobs", "list", "--json")
    assert json.loads(out)[0]["priority"] == 7
    code, out = _run(ws, "jobs", "create", "--media", mid, "--target", "en", "--profile",
                     "fake", "--priority", "101")  # fmt: skip
    assert code == 2, out


def test_jobs_priority_accepts_negative_values(tmp_path: Path) -> None:
    ws, mid = _ws_with_media(tmp_path)
    code, out = _run(ws, "jobs", "create", "--media", mid, "--target", "pt-BR", "--profile",
                     "fake", "--priority", "-5", "--json")  # fmt: skip
    assert code == 0, out
    job_id = json.loads(out)["id"]
    code, out = _run(ws, "jobs", "priority", job_id, "-20", "--json")
    assert code == 0, out
    assert json.loads(out)["priority"] == -20


def _ws_with_course(tmp_path: Path, names: list[str]) -> tuple[Path, str]:
    from babelith.domain.ids import new_id, utcnow_iso
    from babelith.infrastructure.db.models import Course

    ws = tmp_path / "ws 明"
    ctx = open_context(ws)
    with ctx.session() as s:
        course = Course(id=new_id("crs"), title="c", source_root="C:/c", created_at=utcnow_iso())
        s.add(course)
        s.flush()
        for i, n in enumerate(names):
            m = make_media(s, sha=f"{i:064d}", path=f"C:/c/{n}")
            m.course_id = course.id
        cid = course.id
    ctx.db.dispose()
    return ws, cid


def test_jobs_create_course(tmp_path: Path) -> None:
    ws, cid = _ws_with_course(tmp_path, ["10 luz.mp4", "02 cores.mp4"])
    base = ["jobs", "create", "--target", "pt-BR", "--profile", "fake"]
    code, out = _run(ws, *base, "--course", cid, "--json")
    assert code == 0, out
    data = json.loads(out)
    assert data["course_id"] == cid
    assert [(i["path"], i["status"]) for i in data["items"]] == [
        ("02 cores.mp4", "created"), ("10 luz.mp4", "created"),
    ]  # fmt: skip
    code, out = _run(ws, *base, "--course", cid)
    assert code == 0 and out.count("existente:") == 2, out
    code, out = _run(ws, *base, "--course", cid, "--media", "med_x")
    assert code == 2, out
    code, out = _run(ws, *base, "--course", cid, "--idempotency-key", "k")
    assert code == 2, out
    code, out = _run(ws, *base)
    assert code == 2, out
    code, out = _run(ws, *base, "--course", "crs_missing")
    assert code == 2, out


def test_jobs_create_course_with_a_failed_item_exits_4(tmp_path: Path) -> None:
    ws, cid = _ws_with_course(tmp_path, ["01.mp4"])
    code, out = _run(ws, "jobs", "create", "--course", cid, "--target", "pt-BR", "--profile",
                     "fake", "--mode", "full", "--voice", "voz_inexistente", "--json")  # fmt: skip
    assert code == 4, out
    assert json.loads(out)["items"][0]["status"] == "failed"


def test_worker_json_reports_the_suspended_reason(tmp_path: Path) -> None:
    ws, _ = _ws_with_media(tmp_path)
    (ws / "config.yaml").write_text(
        "schema_version: 1\nexecution:\n  min_free_disk_mb: 0\n", encoding="utf-8"
    )
    code, out = _run(ws, "worker", "run", "--until-idle", "--json")
    assert code == 0, out
    assert json.loads(out)["suspended_reason"] is None
