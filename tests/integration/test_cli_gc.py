import json
import os
import time
from pathlib import Path

from typer.testing import CliRunner

from babelith.cli import app
from babelith.cli.common import open_context
from babelith.infrastructure.lock import WorkerLock

OLD = time.time() - 30 * 24 * 3600


def _ws(tmp_path: Path) -> tuple[Path, Path]:
    ws = tmp_path / "ws 明"
    ctx = open_context(ws)
    ctx.db.dispose()
    staging = ws / "cache" / "tts" / "staging" / "k.wav"
    staging.parent.mkdir(parents=True)
    staging.write_bytes(b"x" * 10)
    os.utime(staging, (OLD, OLD))
    return ws, staging


def _run(ws: Path, *args: str) -> tuple[int, str]:
    r = CliRunner().invoke(app, ["--workspace", str(ws), *args])
    return r.exit_code, r.output


def test_gc_dry_run_then_apply(tmp_path: Path) -> None:
    ws, staging = _ws(tmp_path)
    code, out = _run(ws, "gc")
    assert code == 0, out
    assert "staging" in out and "nada foi removido" in out and staging.exists()
    code, out = _run(ws, "gc", "--json")
    data = json.loads(out)
    assert data["dry_run"] is True and data["plan"]["staging"] == {"items": 1, "bytes": 10}
    assert data["result"] is None
    code, out = _run(ws, "gc", "--apply", "--json")
    assert code == 0, out
    assert json.loads(out)["result"]["removed"] == 1 and not staging.exists()


def test_gc_refuses_while_the_worker_runs(tmp_path: Path) -> None:
    ws, staging = _ws(tmp_path)
    with WorkerLock(ws / "worker.lock", "wks_test"):
        code, out = _run(ws, "gc", "--apply")
    assert code == 5, out
    assert "worker" in out and staging.exists()


def test_gc_verify_reports_corrupt_artifacts(tmp_path: Path) -> None:
    from fixtures.db import make_job, make_media, make_task

    from babelith.infrastructure.artifacts import artifact_path, promote, record_output

    ws, _ = _ws(tmp_path)
    ctx = open_context(ws)
    with ctx.session() as s:
        task = make_task(s, make_job(s, make_media(s).id).id, state="succeeded")
        src = ctx.ws.tmp_dir / "a.bin"
        src.write_bytes(b"good")
        art = promote(s, ctx.ws, src, "blob", "bin")
        record_output(s, task.id, "out", art)
        path = artifact_path(ctx.ws, art)
    ctx.db.dispose()
    path.write_bytes(b"bad!")
    code, out = _run(ws, "gc", "--verify", "--json")
    assert code == 4, out
    assert json.loads(out)["verify"]["bad"] == 1
