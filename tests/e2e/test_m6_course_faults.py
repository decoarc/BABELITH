"""M6 fault injection at course level (ADR 0008 §8), through the real CLI and the fake profile:
kills in ASR/TTS/commit, low disk, quota, OOM in one job, changed source, cancel."""

import json
import shutil
import sqlite3
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from test_m4_cli_e2e import _env, _kill_tree, cli

from babelith.util.faults import FAULT_ENV, FAULT_EXIT

REPO = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.ffmpeg, pytest.mark.slow]
LESSONS = ("01 intro.mp4", "02 cores.mp4", "10 luz.mp4")


# ---------------------------------------------------------------- harness
def profiles(tmp: Path, *, asr: dict[str, Any] | None = None, tts: dict[str, Any] | None = None,
             name: str = "fake", device: str | None = None) -> Path:  # fmt: skip
    d = tmp / "perfis"
    d.mkdir(exist_ok=True)
    prof = yaml.safe_load((REPO / "config" / "profiles" / "fake.yaml").read_text("utf-8"))
    prof["name"] = name
    prof["params"]["utterances"]["units_per_task"] = 1
    prof["params"]["asr"]["behavior"] = asr or {}
    prof["params"]["tts"]["behavior"] = tts or {}
    if device is not None:  # a different runtime batch: its behavior never serves other jobs
        prof["params"]["asr"]["device"] = device
    (d / f"{name}.yaml").write_text(yaml.safe_dump(prof, allow_unicode=True), "utf-8")
    return d


def make_course(tmp: Path, lesson: Path, names: tuple[str, ...] = LESSONS) -> Path:
    course = tmp / "curso pintura 明"
    course.mkdir()
    for n in names:
        shutil.copy(lesson, course / n)
    return course


def ok(r: subprocess.CompletedProcess[str]) -> Any:
    assert r.returncode == 0, (r.returncode, r.stdout[-2000:], r.stderr[-4000:])
    return json.loads(r.stdout) if r.stdout.strip().startswith(("{", "[")) else r.stdout


def import_course(ws: Path, env: dict[str, str], course: Path) -> str:
    return ok(cli(ws, env, "import", str(course), "--json"))["course_id"]


def create_course_jobs(ws: Path, env: dict[str, str], course_id: str) -> list[str]:
    data = ok(cli(ws, env, "jobs", "create", "--course", course_id, "--source", "en", "--target",
                  "pt-BR", "--profile", "fake", "--mode", "full", "--json"))  # fmt: skip
    return [i["job_id"] for i in data["items"]]


def query(ws: Path, sql: str, *args: Any) -> list[tuple[Any, ...]]:
    db = ws / "db" / "babelith.sqlite3"
    if not db.is_file():
        return []
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=5)
    try:
        return con.execute(sql, args).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        con.close()


def wait_for(pred: Callable[[], bool], what: str, timeout: float = 240) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return
        time.sleep(0.2)
    raise AssertionError(f"timeout esperando: {what}")


def running_in(ws: Path, stages: tuple[str, ...], job_id: str | None = None) -> bool:
    marks = ",".join("?" * len(stages))
    sql = (f"SELECT count(*) FROM task_attempt a JOIN task t ON t.id = a.task_id "
           f"WHERE a.status = 'running' AND t.stage IN ({marks})")  # fmt: skip
    args: list[Any] = list(stages)
    if job_id is not None:
        sql += " AND t.job_id = ?"
        args.append(job_id)
    rows = query(ws, sql, *args)
    return bool(rows and rows[0][0])


def succeeded(ws: Path, stage: str) -> int:
    rows = query(ws, "SELECT count(*) FROM task WHERE stage = ? AND state = 'succeeded'", stage)
    return int(rows[0][0]) if rows else 0


def job_states(ws: Path, ids: list[str]) -> list[str]:
    rows = dict(query(ws, "SELECT id, state FROM job"))
    return [rows[i] for i in ids]


def worker(ws: Path, env: dict[str, str], *extra: str) -> subprocess.Popen[bytes]:
    cmd = ["uv", "run", "--frozen", "babelith", "--workspace", str(ws), "worker", "run", *extra]
    return subprocess.Popen(cmd, cwd=REPO, env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)  # fmt: skip


def set_config(ws: Path, **execution: Any) -> None:
    (ws / "config.yaml").write_text(
        yaml.safe_dump({"schema_version": 1, "execution": execution}), "utf-8"
    )


def first_lesson_only(ws: Path, env: dict[str, str], ids: list[str]) -> None:
    """Mid-course state: lesson 1 done, the others still queued (paused while 1 ran)."""
    for job_id in ids[1:]:
        ok(cli(ws, env, "jobs", "pause", job_id))
    ok(cli(ws, env, "worker", "run", "--until-idle", "--json"))
    assert job_states(ws, ids) == ["completed"] + ["paused"] * (len(ids) - 1)
    for job_id in ids[1:]:
        ok(cli(ws, env, "jobs", "resume", job_id))


def redone_tasks(ws: Path) -> list[tuple[str, str]]:
    """Tasks that succeeded more than once. A job with an automatic re-fit (fit_budget rows)
    legitimately redoes adapt/tts/fit/mix, so those stages are excluded for it."""
    rows = query(
        ws,
        """
        SELECT t.job_id, t.stage FROM task t JOIN task_attempt a ON a.task_id = t.id
        WHERE a.status = 'succeeded' GROUP BY t.id HAVING count(*) > 1""",
    )
    refit = {r[0] for r in query(ws, "SELECT DISTINCT job_id FROM fit_budget")}
    return [(j, s) for j, s in rows
            if not (j in refit and s in ("adapt", "tts", "fit", "mix"))]  # fmt: skip


def assert_course_healthy(ws: Path, env: dict[str, str], course_id: str) -> dict[str, Any]:
    states = [r[0] for r in query(ws, "SELECT state FROM job")]
    assert states and all(s in ("completed", "completed_with_warnings", "failed", "cancelled")
                          for s in states), states  # fmt: skip
    report = ok(cli(ws, env, "courses", "status", course_id, "--json"))
    assert report["problems"] == []
    assert redone_tasks(ws) == []
    verify = ok(cli(ws, env, "gc", "--verify", "--json"))["verify"]
    assert verify["bad"] == 0 and verify["checked"] > 0
    return report


# ---------------------------------------------------------------- tests
def kill_scenario(tmp_path: Path, lesson: Path) -> tuple[Path, dict[str, str], str, list[str], int]:
    """Kill the worker in ASR and in TTS, crash it after promotion (fit) and just before the DB
    commit (mix), then finish. Returns workspace, env, course id, job ids, crash exits."""
    ws = tmp_path / "ws 明"
    env = _env(profiles(tmp_path, asr={"delay_ms": 3000}, tts={"delay_ms": 1500}))
    cid = import_course(ws, env, make_course(tmp_path, lesson))
    ids = create_course_jobs(ws, env, cid)
    # 1) kill during ASR
    w = worker(ws, env)
    wait_for(lambda: running_in(ws, ("asr", "detect_language")), "ASR em execução")
    time.sleep(1.0)
    _kill_tree(w)
    # 2) kill during TTS, after at least one take batch succeeded
    w = worker(ws, env)
    wait_for(lambda: succeeded(ws, "tts") >= 1 and running_in(ws, ("tts",)), "TTS em execução")
    time.sleep(0.5)
    _kill_tree(w)
    # 3) crash between promotion and commit (fit), then 4) just before the DB commit (mix)
    set_config(ws, gc_safety_hours=0)
    r = cli(ws, {**env, FAULT_ENV: "commit.after_promote@fit"}, "worker", "run", "--until-idle")
    assert r.returncode == FAULT_EXIT and "fault commit.after_promote" in r.stderr, r.stderr[-2000:]
    plan = ok(cli(ws, env, "gc", "--json"))["plan"]
    assert plan["loose_file"]["items"] >= 1  # the renamed-but-uncommitted fit document
    r = cli(ws, {**env, FAULT_ENV: "commit.before_db_commit@mix"}, "worker", "run", "--until-idle")
    assert r.returncode == FAULT_EXIT, r.stderr[-2000:]
    ok(cli(ws, env, "worker", "run", "--until-idle", "--json"))
    return ws, env, cid, ids, 2


def test_kills_in_asr_tts_and_commit(tmp_path: Path, video_lesson_1min: Path) -> None:
    ws, env, cid, ids, _ = kill_scenario(tmp_path, video_lesson_1min)
    assert job_states(ws, ids) == ["completed"] * 3
    interrupted = query(ws, "SELECT count(*) FROM task_attempt WHERE status = 'interrupted'")
    assert interrupted[0][0] >= 4
    assert_course_healthy(ws, env, cid)


def test_disk_low_mid_course_then_resume(tmp_path: Path, video_lesson_1min: Path) -> None:
    ws = tmp_path / "ws 明"
    env = _env(profiles(tmp_path))
    cid = import_course(ws, env, make_course(tmp_path, video_lesson_1min))
    ids = create_course_jobs(ws, env, cid)
    set_config(ws, min_free_disk_mb=0)
    first_lesson_only(ws, env, ids)
    set_config(ws, min_free_disk_mb=10**9)
    out = ok(cli(ws, env, "worker", "run", "--until-idle", "--json"))
    assert out["suspended_reason"] == "disk"  # one actionable failure, the rest waits
    failed = query(ws, "SELECT id, last_error_code FROM job WHERE state = 'failed'")
    assert len(failed) == 1 and failed[0][1] == "DISK_FULL", failed
    assert sorted(job_states(ws, ids)) == ["completed", "failed", "queued"]
    set_config(ws, min_free_disk_mb=0)
    ok(cli(ws, env, "jobs", "retry", failed[0][0]))
    ok(cli(ws, env, "worker", "run", "--until-idle", "--json"))
    assert job_states(ws, ids) == ["completed"] * 3
    assert_course_healthy(ws, env, cid)


def test_quota_mid_course_then_gc(tmp_path: Path, video_lesson_1min: Path) -> None:
    ws = tmp_path / "ws 明"
    env = _env(profiles(tmp_path))
    cid = import_course(ws, env, make_course(tmp_path, video_lesson_1min, LESSONS[:2]))
    ids = create_course_jobs(ws, env, cid)
    set_config(ws, min_free_disk_mb=0)
    first_lesson_only(ws, env, ids)
    set_config(ws, min_free_disk_mb=0, workspace_quota_mb=1)
    out = ok(cli(ws, env, "worker", "run", "--until-idle", "--json"))
    assert out["suspended_reason"] == "quota"
    assert "failed" not in job_states(ws, ids)
    ok(cli(ws, env, "gc", "--apply", "--json"))
    set_config(ws, min_free_disk_mb=0, workspace_quota_mb=100_000)
    ok(cli(ws, env, "worker", "run", "--until-idle", "--json"))
    assert job_states(ws, ids) == ["completed"] * 2
    assert_course_healthy(ws, env, cid)


def test_oom_in_one_job_others_finish(tmp_path: Path, video_lesson_1min: Path) -> None:
    ws = tmp_path / "ws 明"
    profiles(tmp_path)
    env = _env(profiles(tmp_path, asr={"fail_code_on": {"OOM": 1}}, name="fake_oom",
                        device="oom"))  # fmt: skip
    cid = import_course(ws, env, make_course(tmp_path, video_lesson_1min))
    media = query(ws, "SELECT id, canonical_path FROM media_asset ORDER BY canonical_path")
    ids: list[str] = []
    for media_id, path in media:
        prof = "fake_oom" if path.endswith("02 cores.mp4") else "fake"
        ids.append(ok(cli(ws, env, "jobs", "create", "--media", media_id, "--source", "en",
                          "--target", "pt-BR", "--profile", prof, "--mode", "full",
                          "--json"))["id"])  # fmt: skip
    ok(cli(ws, env, "worker", "run", "--until-idle", "--json"))  # one run: never crashes
    assert job_states(ws, ids) == ["completed", "failed", "completed"]
    code = query(ws, "SELECT last_error_code FROM job WHERE profile_name = 'fake_oom'")
    assert code == [("OOM",)]
    report = assert_course_healthy(ws, env, cid)
    assert report["counts"]["failed"] == 1 and report["counts"]["ready"] == 2


def test_changed_source_fails_only_that_job(tmp_path: Path, video_lesson_1min: Path) -> None:
    ws = tmp_path / "ws 明"
    env = _env(profiles(tmp_path))
    course = make_course(tmp_path, video_lesson_1min, LESSONS[:2])
    cid = import_course(ws, env, course)
    ids = create_course_jobs(ws, env, cid)
    with (course / LESSONS[1]).open("ab") as f:
        f.write(b"\0")
    ok(cli(ws, env, "worker", "run", "--until-idle", "--json"))
    assert job_states(ws, ids) == ["completed", "failed"]
    err = query(ws, "SELECT last_error FROM job WHERE id = ?", ids[1])[0][0]
    assert "mudou" in err
    assert_course_healthy(ws, env, cid)


def test_cancel_one_job_others_finish(tmp_path: Path, video_lesson_1min: Path) -> None:
    ws = tmp_path / "ws 明"
    env = _env(profiles(tmp_path, asr={"delay_ms": 3000}))
    cid = import_course(ws, env, make_course(tmp_path, video_lesson_1min))
    ids = create_course_jobs(ws, env, cid)
    ok(cli(ws, env, "jobs", "priority", ids[1], "10"))  # make 02 run first
    w = worker(ws, env, "--until-idle")
    wait_for(lambda: running_in(ws, ("asr", "detect_language"), ids[1]), "ASR da aula 02")
    ok(cli(ws, env, "jobs", "cancel", ids[1]))
    assert w.wait(600) == 0
    assert job_states(ws, ids) == ["completed", "cancelled", "completed"]
    assert_course_healthy(ws, env, cid)
