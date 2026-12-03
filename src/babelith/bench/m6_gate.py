"""M6 gate (spec §13, ADR 0008 §10): a course of several lessons, ≥3 h, end to end, offline,
surviving kills in ASR, TTS and commit without redoing finished work.

``collect_m6`` reads the course from the database; ``evaluate_m6_gate`` is pure. Ids, codes
and numbers only: no lesson text.

    uv run python -m babelith.bench.m6_gate --course <id> [--workspace DIR]
        [--offline yes|no|unknown] [--crash-exits N] [--peaks CSV]
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from babelith.application.courses import course_media, course_status
from babelith.domain.states import JobState
from babelith.infrastructure.db.models import FitBudget, Job, Task, TaskAttempt
from babelith.infrastructure.workspace import Workspace

CHECKS = ("several_videos", "duration_3h", "all_terminal", "no_problems", "no_redone_tasks",
          "killed_in_asr", "killed_in_tts", "crashed_in_commit", "offline")  # fmt: skip
THREE_HOURS_MS = 3 * 3600 * 1000
_TERMINAL = {JobState.completed, JobState.completed_with_warnings, JobState.failed,
             JobState.cancelled}  # fmt: skip
_DONE = {JobState.completed, JobState.completed_with_warnings}
_REFIT_STAGES = {"adapt", "tts", "fit", "mix"}  # legitimately redone by an automatic re-fit


@dataclass(frozen=True)
class M6Snapshot:
    course_id: str
    total_duration_ms: int
    jobs: int
    terminal: int
    completed: int
    problems: int
    redone_tasks: int
    interrupted_by_stage: dict[str, int]
    crash_exits: int
    offline_confirmed: bool | None
    stage_wall_s: dict[str, float] = field(default_factory=lambda: {})
    peak_vram_mb: float | None = None
    peak_ram_mb: float | None = None


def evaluate_m6_gate(snap: M6Snapshot, *, min_duration_ms: int = THREE_HOURS_MS) -> dict[str, bool]:
    stages = snap.interrupted_by_stage
    return {
        "several_videos": snap.jobs >= 2,
        "duration_3h": snap.total_duration_ms >= min_duration_ms,
        "all_terminal": snap.jobs > 0 and snap.terminal == snap.jobs,
        "no_problems": snap.problems == 0,
        "no_redone_tasks": snap.redone_tasks == 0,
        "killed_in_asr": stages.get("asr", 0) + stages.get("detect_language", 0) >= 1,
        "killed_in_tts": stages.get("tts", 0) >= 1,
        "crashed_in_commit": snap.crash_exits >= 1,
        "offline": snap.offline_confirmed is True,
    }


def _redone(session: Session, job_ids: list[str]) -> int:
    refit = set(session.scalars(select(FitBudget.job_id).where(FitBudget.job_id.in_(job_ids))))
    rows = session.execute(
        select(Task.job_id, Task.stage)
        .join(TaskAttempt, TaskAttempt.task_id == Task.id)
        .where(Task.job_id.in_(job_ids), TaskAttempt.status == "succeeded")
        .group_by(Task.id)
        .having(func.count() > 1)
    ).all()
    return sum(1 for job_id, stage in rows if not (job_id in refit and stage in _REFIT_STAGES))


def collect_m6(
    session: Session,
    ws: Workspace,
    course_id: str,
    *,
    offline_confirmed: bool | None,
    crash_exits: int,
    peaks: dict[str, float | None],
) -> M6Snapshot:
    report = course_status(session, ws, course_id)
    media_ids = [m.id for m in course_media(session, course_id)]
    jobs = list(session.scalars(select(Job).where(Job.media_id.in_(media_ids))))
    job_ids = [j.id for j in jobs]
    interrupted: Counter[str] = Counter()
    wall: dict[str, float] = {}
    rows = session.execute(
        select(Task.stage, TaskAttempt.status, TaskAttempt.metrics_json)
        .join(TaskAttempt, TaskAttempt.task_id == Task.id)
        .where(Task.job_id.in_(job_ids))
    ).all()
    for stage, status, metrics in rows:
        if status == "interrupted":
            interrupted[stage] += 1
        elif status == "succeeded":
            try:
                spent = float(json.loads(metrics or "{}").get("wall_s") or 0.0)
                wall[stage] = wall.get(stage, 0.0) + spent
            except (ValueError, TypeError, AttributeError):
                continue
    return M6Snapshot(
        course_id=course_id,
        total_duration_ms=report.total_duration_ms,
        jobs=len(jobs),
        terminal=sum(j.state in _TERMINAL for j in jobs),
        completed=sum(j.state in _DONE for j in jobs),
        problems=len(report.problems),
        redone_tasks=_redone(session, job_ids),
        interrupted_by_stage=dict(interrupted),
        crash_exits=crash_exits,
        offline_confirmed=offline_confirmed,
        stage_wall_s={k: round(v, 1) for k, v in sorted(wall.items())},
        peak_vram_mb=peaks.get("vram_mb"),
        peak_ram_mb=peaks.get("ram_mb"),
    )


def read_peaks(path: Path | None) -> dict[str, float | None]:
    """Maxima of the ``vram_mb`` and ``ram_mb`` columns of the sampler CSV (blank cells
    ignored); ``None`` when the file or a column has no value."""
    out: dict[str, float | None] = {"vram_mb": None, "ram_mb": None}
    if path is None or not path.is_file():
        return out
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            for key in out:
                try:
                    value = float(row.get(key) or "")
                except ValueError:
                    continue
                cur = out[key]
                out[key] = value if cur is None else max(cur, value)
    return out


def render_markdown(snap: M6Snapshot, checks: dict[str, bool]) -> str:
    hours = snap.total_duration_ms / 3_600_000
    lines = [
        f"# Gate M6 — curso {snap.course_id}",
        "",
        f"- Aulas: {snap.jobs} ({snap.completed} concluídas, {snap.terminal} terminais), "
        f"{hours:.2f} h",
        f"- Interrupções por estágio: {snap.interrupted_by_stage or '{}'}; "
        f"crashes no commit: {snap.crash_exits}",
        f"- Tasks refeitas: {snap.redone_tasks}; problemas estruturais: {snap.problems}",
        f"- Pico de VRAM: {snap.peak_vram_mb} MB; pico de RAM: {snap.peak_ram_mb} MB",
        f"- Tempo por estágio (s): {snap.stage_wall_s}",
        "",
        "| Check | Estado |",
        "|---|---|",
    ]
    lines += [f"| `{c}` | {'PASS' if ok else 'FAIL'} |" for c, ok in checks.items()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    from babelith.application.context import open_context

    sys.stdout.reconfigure(encoding="utf-8")  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType]
    ap = argparse.ArgumentParser(prog="babelith.bench.m6_gate")
    ap.add_argument("--course", required=True)
    ap.add_argument("--workspace", type=Path, default=None)
    ap.add_argument("--offline", choices=("yes", "no", "unknown"), default="unknown")
    ap.add_argument("--crash-exits", type=int, default=0)
    ap.add_argument("--peaks", type=Path, default=None)
    ap.add_argument("--min-hours", type=float, default=3.0)
    args = ap.parse_args(argv)
    offline = {"yes": True, "no": False, "unknown": None}[args.offline]
    ctx = open_context(args.workspace)
    with ctx.session() as s:
        snap = collect_m6(s, ctx.ws, args.course, offline_confirmed=offline,
                          crash_exits=args.crash_exits, peaks=read_peaks(args.peaks))  # fmt: skip
    checks = evaluate_m6_gate(snap, min_duration_ms=int(args.min_hours * 3_600_000))
    base = ctx.ws.logs_dir / f"m6-gate-{args.course}"
    report = {"checks": checks, "snapshot": asdict(snap)}
    base.with_suffix(".json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    md = render_markdown(snap, checks)
    base.with_suffix(".md").write_text(md, encoding="utf-8")
    print(md)
    print(f"relatório: {base.with_suffix('.md')}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
