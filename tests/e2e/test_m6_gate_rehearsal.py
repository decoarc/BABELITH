"""M6 gate rehearsal with the fake profile: the kill scenario on a 3-lesson course, then the
gate module through its command line (duration floor lowered: the lessons are 60 s)."""

import json
import subprocess
from pathlib import Path

import pytest
from test_m6_course_faults import kill_scenario

from babelith.application.context import open_context
from babelith.bench.m6_gate import collect_m6, evaluate_m6_gate

REPO = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.ffmpeg, pytest.mark.slow]


def test_gate_rehearsal_passes(tmp_path: Path, video_lesson_1min: Path) -> None:
    ws, env, cid, _ids, crashes = kill_scenario(tmp_path, video_lesson_1min)
    ctx = open_context(ws)
    with ctx.session() as s:
        snap = collect_m6(s, ctx.ws, cid, offline_confirmed=True, crash_exits=crashes,
                          peaks={"vram_mb": None, "ram_mb": None})  # fmt: skip
    ctx.db.dispose()
    checks = evaluate_m6_gate(snap, min_duration_ms=0)
    assert all(checks.values()), (checks, snap)
    assert snap.jobs == 3 and snap.redone_tasks == 0
    r = subprocess.run(
        ["uv", "run", "--frozen", "python", "-m", "babelith.bench.m6_gate", "--course", cid,
         "--workspace", str(ws), "--offline", "yes", "--crash-exits", str(crashes),
         "--min-hours", "0"],
        cwd=REPO, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )  # fmt: skip
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "`crashed_in_commit` | PASS" in r.stdout
    report = json.loads((ws / "logs" / f"m6-gate-{cid}.json").read_text("utf-8"))
    assert all(report["checks"].values())
