"""Wait until a stage reaches a state in the workspace database (read-only), for the gate
runner to pick the moment to kill the worker.

    uv run python scripts/m6/wait_for.py --workspace DIR --stage asr,detect_language --running
    uv run python scripts/m6/wait_for.py --workspace DIR --stage tts --succeeded 2 --running

Exit 0 when the condition holds, 2 when the stage already finished without it, 1 on
timeout. Prints nothing but the outcome (no lesson text).
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from pathlib import Path


def _count(db: Path, sql: str, args: list[str]) -> int:
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=5)
    try:
        return int(con.execute(sql, args).fetchone()[0])
    except sqlite3.OperationalError:
        return 0
    finally:
        con.close()


def check(db: Path, stages: list[str], running: bool, succeeded: int) -> str:
    """``ok`` when the condition holds; ``passed`` when the stage has tasks and none is still
    open (the moment was missed, never wait for it); ``wait`` otherwise."""
    marks = ",".join("?" * len(stages))
    done = _count(db, f"SELECT count(*) FROM task WHERE state = 'succeeded' "
                      f"AND stage IN ({marks})", stages)  # fmt: skip
    live = _count(db, f"SELECT count(*) FROM task_attempt a JOIN task t ON t.id = a.task_id "
                      f"WHERE a.status = 'running' AND t.stage IN ({marks})", stages)  # fmt: skip
    if done >= succeeded and (live > 0 or not running):
        return "ok"
    total = _count(db, f"SELECT count(*) FROM task WHERE stage IN ({marks})", stages)
    still = _count(db, f"SELECT count(*) FROM task WHERE stage IN ({marks}) AND state IN "
                       f"('pending', 'ready', 'running', 'retry_wait')", stages)  # fmt: skip
    return "passed" if total > 0 and still == 0 else "wait"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--stage", required=True, help="comma list")
    ap.add_argument("--running", action="store_true")
    ap.add_argument("--succeeded", type=int, default=0)
    ap.add_argument("--timeout", type=float, default=6 * 3600)
    args = ap.parse_args()
    db = args.workspace / "db" / "babelith.sqlite3"
    stages = [s.strip() for s in args.stage.split(",") if s.strip()]
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        state = check(db, stages, args.running, args.succeeded) if db.is_file() else "wait"
        if state == "ok":
            print(f"ok: {','.join(stages)}")
            return 0
        if state == "passed":
            print(f"passou: {','.join(stages)} já terminou")
            return 2
        time.sleep(1.0)
    print(f"timeout: {','.join(stages)}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
