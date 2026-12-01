"""M1 end-to-end through the real CLI (`uv run babelith ...`), Unicode workspace and media."""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

XFAIL_M3 = pytest.mark.xfail(strict=True, reason="executores M3 pendentes (Task 7)")

REPO = Path(__file__).resolve().parents[2]
HOLD_LOCK = REPO / "tests" / "fixtures" / "runtimes" / "hold_lock.py"
pytestmark = [pytest.mark.ffmpeg, pytest.mark.slow]


def cli(ws: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(
        ["uv", "run", "--frozen", "babelith", "--workspace", str(ws), *args],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", env=env, timeout=300,
    )  # fmt: skip


@XFAIL_M3
def test_m1_cli_flow(tmp_path: Path, video_with_audio: Path) -> None:
    ws = tmp_path / "workspace 明暗 ação"

    r = cli(ws, "import", str(video_with_audio), "--json")
    assert r.returncode == 0, r.stderr
    media_id = json.loads(r.stdout)["items"][0]["media_id"]

    create = [
        "jobs", "create", "--media", media_id, "--source", "en", "--target", "pt-BR",
        "--mode", "subtitles", "--profile", "fake", "--idempotency-key", "k1", "--json",
    ]  # fmt: skip
    r = cli(ws, *create)
    assert r.returncode == 0, r.stderr
    job_id = json.loads(r.stdout)["id"]
    r = cli(ws, *create)
    assert r.returncode == 0 and json.loads(r.stdout)["id"] == job_id
    conflict = [a if a != "pt-BR" else "en" for a in create]
    assert cli(ws, *conflict).returncode == 5

    r = cli(ws, "worker", "run", "--until-idle", "--json")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["tasks_succeeded"] == 4  # extract, plan_chunks, asr chunk, merge

    r = cli(ws, "jobs", "status", job_id, "--json")
    st = json.loads(r.stdout)
    assert st["state"] == "completed"
    assert [t["state"] for t in st["tasks"]] == ["succeeded"] * 4

    holder = subprocess.Popen(
        [sys.executable, str(HOLD_LOCK), str(ws / "worker.lock")], stdout=subprocess.PIPE
    )
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == b"locked"
        r = cli(ws, "worker", "run", "--until-idle")
        assert r.returncode == 4 and "já está em execução" in r.stderr
    finally:
        holder.kill()
        holder.wait()

    r = cli(ws, "jobs", "create", "--media", media_id, "--target", "pt-BR", "--profile", "balanced")
    assert r.returncode == 3 and "MODEL_NOT_INSTALLED" in r.stderr

    # nenhum texto de aula (saída do ASR fake) em logs nem em eventos
    log_text = "".join(p.read_text("utf-8") for p in (ws / "logs").glob("babelith.log*"))
    assert "fake 0" not in log_text
    con = sqlite3.connect(ws / "db" / "babelith.sqlite3")
    try:
        payloads = " ".join(row[0] for row in con.execute("SELECT payload_json FROM job_event"))
    finally:
        con.close()
    assert payloads and "fake 0" not in payloads
