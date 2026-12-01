"""M2 end-to-end through the real CLI: chunked transcription, SRT export, double kill/restart."""

import contextlib
import json
import os
import re
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any

import psutil
import pytest
import yaml
from sqlalchemy import select

from babelith.application.context import open_context
from babelith.application.jobs import job_status, job_tasks
from babelith.bench.m2_gate import collect_snapshot, evaluate_gate, gate_metrics
from babelith.infrastructure.db.models import Chunk, TaskAttempt

REPO = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.ffmpeg, pytest.mark.slow]


def _profiles(tmp: Path, behavior: dict[str, Any]) -> Path:
    d = tmp / "perfis"
    d.mkdir(exist_ok=True)
    prof = yaml.safe_load((REPO / "config" / "profiles" / "fake.yaml").read_text("utf-8"))
    prof["params"]["chunking"]["target_ms"] = 180_000
    prof["params"]["asr"] = {"model": "fake", "behavior": behavior}
    (d / "fake.yaml").write_text(yaml.safe_dump(prof), "utf-8")
    return d


def _env(profiles: Path) -> dict[str, str]:
    return {**os.environ, "PYTHONIOENCODING": "utf-8", "BABELITH_PROFILES_DIR": str(profiles)}


def cli(ws: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", "--frozen", "babelith", "--workspace", str(ws), *args],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", env=env, timeout=300,
    )  # fmt: skip


def _create(ws: Path, env: dict[str, str], media: Path) -> str:
    r = cli(ws, env, "import", str(media), "--json")
    assert r.returncode == 0, r.stderr
    media_id = json.loads(r.stdout)["items"][0]["media_id"]
    r = cli(ws, env, "jobs", "create", "--media", media_id, "--source", "en", "--target",
            "pt-BR", "--profile", "fake", "--json")  # fmt: skip
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["id"]


def test_m2_flow_import_create_worker_export(tmp_path: Path, audio_9min: Path) -> None:
    ws = tmp_path / "ws 明 ação"
    env = _env(_profiles(tmp_path, {}))
    job_id = _create(ws, env, audio_9min)
    r = cli(ws, env, "worker", "run", "--until-idle", "--json")
    assert r.returncode == 0, r.stderr
    r = cli(ws, env, "jobs", "status", job_id, "--json")
    st = json.loads(r.stdout)
    assert st["state"] == "completed" and st["chunks"]["succeeded"] == 3
    assert Path(st["outputs"]["srt_source"]).is_file()
    r = cli(ws, env, "export", job_id, "--format", "srt", "--json")
    assert r.returncode == 0, r.stderr
    out, target = (Path(p) for p in json.loads(r.stdout)["paths"])
    assert out.parent == ws / "exports" / "sem-curso" / "aula-longa" / "pt-br" / "r1"
    assert out.name == "aula-longa.en.srt" and target.name == "aula-longa.pt-BR.srt"
    text = out.read_bytes().decode("utf-8")
    assert text.startswith("1\n00:00:00,000 --> ") and "fake 0" in text and "\r" not in text
    # every ASR segment, now grouped into sentence cues (line breaks may fall inside "fake N")
    assert len(re.findall(r"fake\s+\d+", text)) == 270


def test_export_never_overwrites(tmp_path: Path, audio_9min: Path) -> None:
    ws = tmp_path / "ws"
    env = _env(_profiles(tmp_path, {}))
    job_id = _create(ws, env, audio_9min)
    assert cli(ws, env, "worker", "run", "--until-idle").returncode == 0
    export = ["export", job_id, "--format", "srt", "--json"]
    first = Path(json.loads(cli(ws, env, *export).stdout)["paths"][0])
    first.write_text("editado pelo usuário", encoding="utf-8")
    second = Path(json.loads(cli(ws, env, *export).stdout)["paths"][0])
    assert second.name == "aula-longa-2.en.srt"
    assert first.read_text("utf-8") == "editado pelo usuário"


def _kill_tree(proc: subprocess.Popen[bytes]) -> None:
    root = psutil.Process(proc.pid)
    procs = [*root.children(recursive=True), root]
    for p in procs:
        with contextlib.suppress(psutil.NoSuchProcess):
            p.kill()
    psutil.wait_procs(procs, timeout=15)
    proc.wait(10)


def _succeeded_chunks(ws: Path, job_id: str) -> int:
    """Read-only poll (no WAL pragma, no write lock) while the worker owns the database."""
    db = ws / "db" / "babelith.sqlite3"
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=5)
    try:
        row = con.execute(
            "SELECT count(*) FROM task WHERE job_id = ? AND stage = 'asr' AND state = 'succeeded'",
            (job_id,),
        ).fetchone()
        return int(row[0])
    finally:
        con.close()


def test_kill_worker_twice_mid_asr_no_chunk_repeated(tmp_path: Path, audio_9min: Path) -> None:
    ws = tmp_path / "ws 明"
    env = _env(_profiles(tmp_path, {"delay_ms": 4000}))
    job_id = _create(ws, env, audio_9min)
    worker = ["uv", "run", "--frozen", "babelith", "--workspace", str(ws), "worker", "run"]
    for target in (1, 2):
        proc = subprocess.Popen(worker, cwd=REPO, env=env, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)  # fmt: skip
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and _succeeded_chunks(ws, job_id) < target:
            time.sleep(0.2)
        time.sleep(1.0)  # well inside the next chunk's 4 s request
        _kill_tree(proc)
        assert _succeeded_chunks(ws, job_id) == target  # the kill landed mid-chunk
    r = cli(ws, env, "worker", "run", "--until-idle", "--json")
    assert r.returncode == 0, r.stderr

    ctx = open_context(ws)
    with ctx.session() as s:
        assert job_status(s, job_id)["state"] == "completed"
        chunks = s.scalars(select(Chunk).where(Chunk.job_id == job_id)).all()
        assert len(chunks) == 3
        asr = sorted((t for t in job_tasks(s, job_id) if t.stage == "asr"),
                     key=lambda t: t.unit_key)  # fmt: skip
        attempts = {
            t.unit_key: [a.status for a in s.scalars(
                select(TaskAttempt).where(TaskAttempt.task_id == t.id)
                .order_by(TaskAttempt.attempt_no, TaskAttempt.started_at))]
            for t in asr
        }  # fmt: skip
        sessions = {
            a.worker_session_id
            for t in asr
            for a in s.scalars(select(TaskAttempt).where(TaskAttempt.task_id == t.id))
            if a.status == "interrupted"
        }
    ctx.db.dispose()
    assert attempts["chunk:0000"] == ["succeeded"]  # finished before the 1st kill: never rerun
    assert attempts["chunk:0001"] == ["interrupted", "succeeded"]
    assert attempts["chunk:0002"] == ["interrupted", "succeeded"]
    assert all(v.count("succeeded") == 1 for v in attempts.values())
    assert len(sessions) == 2  # interrupted by two different worker sessions

    ctx = open_context(ws)
    with ctx.session() as s:
        snap = collect_snapshot(s, ctx.ws, job_id)
    ctx.db.dispose()
    checks = evaluate_gate(snap)
    assert all(checks.values()), checks
    m = gate_metrics(snap)
    assert m["asr_loads"] == 3 and m["worker_sessions"] == 3 and m["chunks"] == 3
