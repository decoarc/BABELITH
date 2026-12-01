import json
from pathlib import Path

from fixtures.db import make_media
from typer.testing import CliRunner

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


def test_cli_jobs_errors(tmp_path: Path) -> None:
    ws, mid = _ws_with_media(tmp_path)
    code, out = _run(ws, "jobs", "create", "--media", mid, "--target", "pt-BR",
                     "--profile", "balanced")  # fmt: skip
    assert code == 3 and "MODEL_NOT_INSTALLED" in out
    assert _run(ws, "jobs", "create", "--media", "med_x", "--target", "pt-BR")[0] == 2
    assert _run(ws, "jobs", "create", "--media", mid, "--target", "xx-yy-zz-ww")[0] == 2
    assert _run(ws, "jobs", "create", "--media", mid, "--target", "pt-BR", "--mode", "nope")[0] == 2
    assert _run(ws, "jobs", "status", "job_nope")[0] == 2
