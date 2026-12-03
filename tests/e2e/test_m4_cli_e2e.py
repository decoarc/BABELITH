"""M4 end-to-end through the real CLI: audio mode (utterances → adaptation → TTS → fit → mix),
export of the dub track (M5), `dub show`/`dub edit` (one take synthesized again), kill mid-TTS."""

import contextlib
import json
import os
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
from babelith.application.jobs import job_tasks
from babelith.audio.qa import analyze_wav
from babelith.dub.takes import TakesDoc
from babelith.infrastructure.artifacts import artifact_path
from babelith.infrastructure.db.models import Artifact, TaskAttempt, TaskOutput

REPO = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.ffmpeg, pytest.mark.slow]


def _profiles(tmp: Path, tts: dict[str, Any] | None = None, upt: int = 2) -> Path:
    d = tmp / "perfis"
    d.mkdir(exist_ok=True)
    prof = yaml.safe_load((REPO / "config" / "profiles" / "fake.yaml").read_text("utf-8"))
    prof["params"]["utterances"]["units_per_task"] = upt
    prof["params"]["tts"]["behavior"] = tts or {}
    (d / "fake.yaml").write_text(yaml.safe_dump(prof, allow_unicode=True), "utf-8")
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
            "pt-BR", "--profile", "fake", "--mode", "audio", "--json")  # fmt: skip
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["id"]


def _takes_docs(ws: Path, job_id: str) -> dict[str, TakesDoc]:
    ctx = open_context(ws)
    out: dict[str, TakesDoc] = {}
    with ctx.session() as s:
        for t in job_tasks(s, job_id):
            if t.stage != "tts" or t.state != "succeeded":
                continue
            o = s.scalars(select(TaskOutput).where(TaskOutput.task_id == t.id)).one()
            art = s.get(Artifact, o.artifact_id)
            assert art is not None
            path = artifact_path(ctx.ws, art)
            out[t.unit_key] = TakesDoc.model_validate_json(path.read_text("utf-8"))
    return out


def test_audio_mode_preview_export_and_edit(tmp_path: Path, audio_1min: Path) -> None:
    ws = tmp_path / "ws 明 ação"
    env = _env(_profiles(tmp_path))
    job_id = _create(ws, env, audio_1min)
    r = cli(ws, env, "worker", "run", "--until-idle", "--json")
    assert r.returncode == 0, r.stderr
    st = json.loads(cli(ws, env, "jobs", "status", job_id, "--json").stdout)
    assert st["state"] == "completed", st

    r = cli(ws, env, "export", job_id, "--json")
    assert r.returncode == 0, r.stderr
    paths = [Path(p) for p in json.loads(r.stdout)["paths"]]
    assert len({p.parent for p in paths}) == 1
    track = next(p for p in paths if p.name == "aula-curta.pt-BR.dub.flac")  # M5: the dub track
    s = analyze_wav(track)
    assert s.sample_rate == 48_000 and s.channels == 2 and abs(s.duration_ms - 60_000) <= 50
    assert any(p.name == "aula-curta.pt-BR.manifest.json" for p in paths)

    r = cli(ws, env, "dub", "show", job_id, "--json")
    assert r.returncode == 0, r.stderr
    units = json.loads(r.stdout)["units"]
    assert units and {u["adaptation_status"] for u in units} == {"passthrough"}
    assert all({"budget_ms", "estimated_ms", "measured_ms", "take"} <= u.keys() for u in units)
    uid = units[1]["id"]
    r = cli(ws, env, "dub", "show", job_id, "--unit", uid)
    assert r.returncode == 0 and units[1]["dub_text"] in r.stdout

    before = _takes_docs(ws, job_id)
    r = cli(ws, env, "dub", "edit", job_id, uid, "--text", "Fala revisada à mão.")
    assert r.returncode == 0, r.stderr
    assert cli(ws, env, "worker", "run", "--until-idle").returncode == 0
    after = _takes_docs(ws, job_id)
    changed = [k for k in after if after[k] != before[k]]
    assert len(changed) == 1 and after[changed[0]].synthesized == 1
    st = json.loads(cli(ws, env, "jobs", "status", job_id, "--json").stdout)
    assert st["state"] == "completed", st
    r = cli(ws, env, "dub", "show", job_id, "--unit", uid, "--json")
    assert json.loads(r.stdout)["units"][0]["adaptation_status"] == "manual"

    assert cli(ws, env, "dub", "edit", job_id, "sen_99999", "--text", "x").returncode == 2
    assert cli(ws, env, "dub", "edit", job_id, uid, "--reset").returncode == 0
    assert cli(ws, env, "dub", "edit", job_id, uid).returncode == 2  # neither --text nor --reset


def _kill_tree(proc: subprocess.Popen[bytes]) -> None:
    root = psutil.Process(proc.pid)
    procs = [*root.children(recursive=True), root]
    for p in procs:
        with contextlib.suppress(psutil.NoSuchProcess):
            p.kill()
    psutil.wait_procs(procs, timeout=15)
    proc.wait(10)


def _tts_succeeded(ws: Path, job_id: str) -> int:
    db = ws / "db" / "babelith.sqlite3"
    if not db.is_file():
        return 0
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=5)
    try:
        row = con.execute(
            "SELECT count(*) FROM task WHERE job_id = ? AND stage = 'tts' AND state = 'succeeded'",
            (job_id,),
        ).fetchone()
        return int(row[0])
    finally:
        con.close()


def test_kill_mid_tts_reuses_cache(tmp_path: Path, audio_1min: Path) -> None:
    ws = tmp_path / "ws 明"
    env = _env(_profiles(tmp_path, {"delay_ms": 4000}, upt=1))
    job_id = _create(ws, env, audio_1min)
    worker = ["uv", "run", "--frozen", "babelith", "--workspace", str(ws), "worker", "run"]
    proc = subprocess.Popen(worker, cwd=REPO, env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)  # fmt: skip
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline and _tts_succeeded(ws, job_id) < 1:
        time.sleep(0.2)
    time.sleep(1.0)  # inside the next batch's 4 s request
    _kill_tree(proc)
    assert _tts_succeeded(ws, job_id) == 1
    r = cli(ws, env, "worker", "run", "--until-idle", "--json")
    assert r.returncode == 0, r.stderr
    docs = _takes_docs(ws, job_id)
    ctx = open_context(ws)
    with ctx.session() as s:
        tts = [t for t in job_tasks(s, job_id) if t.stage == "tts"]
        attempts = {t.unit_key: [a.status for a in s.scalars(
            select(TaskAttempt).where(TaskAttempt.task_id == t.id))] for t in tts}  # fmt: skip
    assert all(v.count("succeeded") == 1 for v in attempts.values())
    assert sum(v.count("interrupted") for v in attempts.values()) == 1
    # every take was synthesized exactly once: the finished batch was not redone
    assert sum(d.synthesized for d in docs.values()) == len(docs) == len(tts)
