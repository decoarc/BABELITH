import importlib.util
import sqlite3
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("wait_for", REPO / "scripts" / "m6" / "wait_for.py")
assert spec is not None and spec.loader is not None
wait_for = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wait_for)


def _db(tmp_path: Path, tasks: list[tuple[str, str, str]], attempts: list[tuple[str, str]]) -> Path:
    db = tmp_path / "x.sqlite3"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE task (id TEXT, stage TEXT, state TEXT)")
    con.execute("CREATE TABLE task_attempt (task_id TEXT, status TEXT)")
    con.executemany("INSERT INTO task VALUES (?, ?, ?)", tasks)
    con.executemany("INSERT INTO task_attempt VALUES (?, ?)", attempts)
    con.commit()
    con.close()
    return db


def test_ok_when_running_and_enough_succeeded(tmp_path: Path) -> None:
    db = _db(tmp_path, [("a", "tts", "succeeded"), ("b", "tts", "succeeded"),
                        ("c", "tts", "running")], [("c", "running")])  # fmt: skip
    assert wait_for.check(db, ["tts"], running=True, succeeded=2) == "ok"


def test_wait_while_the_stage_still_has_open_tasks(tmp_path: Path) -> None:
    db = _db(tmp_path, [("a", "tts", "succeeded"), ("b", "tts", "ready")], [])
    assert wait_for.check(db, ["tts"], running=True, succeeded=2) == "wait"


def test_passed_when_the_stage_has_no_open_task_left(tmp_path: Path) -> None:
    db = _db(tmp_path, [("a", "tts", "succeeded"), ("b", "tts", "succeeded")], [])
    assert wait_for.check(db, ["tts"], running=True, succeeded=2) == "passed"


def test_wait_before_the_stage_exists(tmp_path: Path) -> None:
    db = _db(tmp_path, [("a", "asr", "running")], [("a", "running")])
    assert wait_for.check(db, ["tts"], running=True, succeeded=0) == "wait"
