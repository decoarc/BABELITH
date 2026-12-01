"""M3 end-to-end through the real CLI: subtitle mode (sentences → translation → SRT/VTT
sidecars), target reuse of ASR, double kill mid-translation, export of a job in review."""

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
from babelith.application.jobs import job_status, job_tasks
from babelith.infrastructure.db.models import TaskAttempt

REPO = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.ffmpeg, pytest.mark.slow]


def _profiles(tmp: Path, mt: dict[str, Any] | None = None, upt: int = 2) -> Path:
    d = tmp / "perfis"
    d.mkdir(exist_ok=True)
    prof = yaml.safe_load((REPO / "config" / "profiles" / "fake.yaml").read_text("utf-8"))
    prof["params"]["translate"]["units_per_task"] = upt
    prof["params"]["translate"]["behavior"] = mt or {}
    (d / "fake.yaml").write_text(yaml.safe_dump(prof, allow_unicode=True), "utf-8")
    return d


def _env(profiles: Path) -> dict[str, str]:
    return {**os.environ, "PYTHONIOENCODING": "utf-8", "BABELITH_PROFILES_DIR": str(profiles)}


def cli(ws: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["uv", "run", "--frozen", "babelith", "--workspace", str(ws), *args],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", env=env, timeout=300,
    )  # fmt: skip


def _create(ws: Path, env: dict[str, str], media: Path, source: str = "en",
            target: str = "pt-BR") -> str:  # fmt: skip
    r = cli(ws, env, "import", str(media), "--json")
    assert r.returncode == 0, r.stderr
    media_id = json.loads(r.stdout)["items"][0]["media_id"]
    r = cli(ws, env, "jobs", "create", "--media", media_id, "--source", source, "--target",
            target, "--profile", "fake", "--json")  # fmt: skip
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["id"]


def _cues(text: str) -> list[tuple[str, str]]:
    out = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        if lines[0] == "WEBVTT":
            continue
        i = 0 if " --> " in lines[0] else 1
        out.append((lines[i].split(" --> ")[0], "\n".join(lines[i + 1 :])))
    return out


def test_subtitle_mode_end_to_end_en_and_zh(tmp_path: Path, audio_1min: Path) -> None:
    ws = tmp_path / "ws 明 ação"
    env = _env(_profiles(tmp_path))
    jobs = {src: _create(ws, env, audio_1min, source=src) for src in ("en", "zh-CN")}
    r = cli(ws, env, "worker", "run", "--until-idle", "--json")
    assert r.returncode == 0, r.stderr
    for src, job_id in jobs.items():
        st = json.loads(cli(ws, env, "jobs", "status", job_id, "--json").stdout)
        assert st["state"] == "completed", st
        r = cli(ws, env, "export", job_id, "--format", "all", "--json")
        assert r.returncode == 0, r.stderr
        paths = [Path(p) for p in json.loads(r.stdout)["paths"]]
        assert len(paths) == 4 and len({p.parent for p in paths}) == 1
        assert paths[0].parent == ws / "exports" / "sem-curso" / "aula-curta" / "pt-br" / "r1"
        names = {p.name for p in paths}
        stem = "aula-curta" if src == "en" else "aula-curta-2"  # 2nd export in the same folder
        assert names == {f"{stem}.{src}.srt", f"{stem}.{src}.vtt", f"{stem}.pt-BR.srt",
                         f"{stem}.pt-BR.vtt"}, names  # fmt: skip
        for p in paths:
            raw = p.read_bytes()
            assert b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf")
            cues = _cues(raw.decode("utf-8"))
            assert cues and [c[0] for c in cues] == sorted(c[0] for c in cues)
            if ".pt-BR." in p.name:
                assert all("tradução sen_" in c[1] for c in cues)
            else:
                assert "fake 0" in cues[0][1]
        assert all(p.read_bytes().decode("utf-8").startswith("WEBVTT\n\n")
                   for p in paths if p.suffix == ".vtt")  # fmt: skip


def _asr_attempts(ws: Path, job_id: str) -> list[int]:
    ctx = open_context(ws)
    with ctx.session() as s:
        return [len(s.scalars(select(TaskAttempt).where(TaskAttempt.task_id == t.id)).all())
                for t in job_tasks(s, job_id) if t.stage == "asr"]  # fmt: skip


def test_new_target_job_does_not_rerun_asr(tmp_path: Path, audio_1min: Path) -> None:
    ws = tmp_path / "ws"
    env = _env(_profiles(tmp_path))
    first = _create(ws, env, audio_1min)
    assert cli(ws, env, "worker", "run", "--until-idle").returncode == 0
    second = _create(ws, env, audio_1min, target="zh-CN")
    r = cli(ws, env, "worker", "run", "--until-idle", "--json")
    assert r.returncode == 0, r.stderr
    ctx = open_context(ws)
    with ctx.session() as s:
        own = [t for t in job_tasks(s, second) if t.stage in ("translate", "build_subtitles")]
        assert job_status(s, second)["state"] == "completed"
    assert json.loads(r.stdout)["tasks_succeeded"] == len(own)
    assert _asr_attempts(ws, first) == [1]
    r = cli(ws, env, "export", second, "--format", "srt", "--json")
    paths = [Path(p) for p in json.loads(r.stdout)["paths"]]
    assert sorted(p.name for p in paths) == ["aula-curta.en.srt", "aula-curta.zh-CN.srt"]
    assert paths[0].parent.name == "r1" and paths[0].parent.parent.name == "zh-cn"


def _kill_tree(proc: subprocess.Popen[bytes]) -> None:
    root = psutil.Process(proc.pid)
    procs = [*root.children(recursive=True), root]
    for p in procs:
        with contextlib.suppress(psutil.NoSuchProcess):
            p.kill()
    psutil.wait_procs(procs, timeout=15)
    proc.wait(10)


def _succeeded_batches(ws: Path, job_id: str) -> int:
    db = ws / "db" / "babelith.sqlite3"
    if not db.is_file():
        return 0
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=5)
    try:
        row = con.execute(
            "SELECT count(*) FROM task WHERE job_id = ? AND stage = 'translate' "
            "AND state = 'succeeded'",
            (job_id,),
        ).fetchone()
        return int(row[0])
    finally:
        con.close()


def test_kill_mid_translation_no_batch_repeated(tmp_path: Path, audio_1min: Path) -> None:
    ws = tmp_path / "ws 明"
    env = _env(_profiles(tmp_path, {"delay_ms": 4000}, upt=1))
    job_id = _create(ws, env, audio_1min)
    worker = ["uv", "run", "--frozen", "babelith", "--workspace", str(ws), "worker", "run"]
    for target in (1, 2):
        proc = subprocess.Popen(worker, cwd=REPO, env=env, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)  # fmt: skip
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and _succeeded_batches(ws, job_id) < target:
            time.sleep(0.2)
        time.sleep(1.0)  # inside the next batch's 4 s request
        _kill_tree(proc)
        assert _succeeded_batches(ws, job_id) == target  # the kill landed mid-batch
    r = cli(ws, env, "worker", "run", "--until-idle", "--json")
    assert r.returncode == 0, r.stderr
    ctx = open_context(ws)
    with ctx.session() as s:
        assert job_status(s, job_id)["state"] == "completed"
        tr = sorted((t for t in job_tasks(s, job_id) if t.stage == "translate"),
                    key=lambda t: t.unit_key)  # fmt: skip
        statuses = {
            t.unit_key: [a.status for a in s.scalars(
                select(TaskAttempt).where(TaskAttempt.task_id == t.id)
                .order_by(TaskAttempt.attempt_no, TaskAttempt.started_at))]
            for t in tr
        }  # fmt: skip
    # 1st kill landed in batch 1 (interrupted, then resumed); 2nd kill in batch 2
    assert statuses["batch:0000"] == ["succeeded"]
    assert statuses["batch:0001"] == ["interrupted", "succeeded"]
    assert all(v.count("succeeded") == 1 for v in statuses.values())
    assert sum(v.count("interrupted") for v in statuses.values()) == 2


def test_export_needs_review_warns(tmp_path: Path, audio_1min: Path) -> None:
    ws = tmp_path / "ws"
    env = _env(_profiles(tmp_path, {"cjk_on": ["sen_00001"]}))
    job_id = _create(ws, env, audio_1min)
    assert cli(ws, env, "worker", "run", "--until-idle").returncode == 0
    st = json.loads(cli(ws, env, "jobs", "status", job_id, "--json").stdout)
    assert st["state"] == "needs_review"
    r = cli(ws, env, "export", job_id)
    assert r.returncode == 0, r.stderr
    assert "1 unidade sem tradução" in r.stderr and "jobs issues" in r.stderr
    assert len([line for line in r.stdout.splitlines() if line.strip()]) == 4
