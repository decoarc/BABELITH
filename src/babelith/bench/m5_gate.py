"""M5 gate evaluation (spec §13, ADR 0007): verified PT-BR MKV of real EN/ZH lessons.

``collect`` reads one exported dubbing job (the MKV, its manifest, the mix report, the fit
document, issues and attempts) and re-measures what it can (video packet hash, durations,
loudness of the dub stream); ``evaluate_m5_gate`` is pure. Ids, codes, numbers only: no
lesson text.
"""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.expansion import load_fit
from babelith.application.exports import task_output
from babelith.application.issues import list_issues
from babelith.application.jobs import get_job, job_tasks
from babelith.audio.loudness import measure_loudness
from babelith.export.mux import DUB_TITLE
from babelith.export.verify import raw_streams, stream_duration_ms, video_packet_hash
from babelith.infrastructure.db.models import JobEvent, MediaAsset, Task, TaskAttempt
from babelith.infrastructure.workspace import Workspace
from babelith.media.ffprobe import FFmpegError, probe
from babelith.util.hashing import sha256_file

CHECKS = ("mkv_streams", "video_copy", "duration", "no_unapproved_overlap", "no_open_blockers",
          "source_unchanged", "loudness")  # fmt: skip
DURATION_TOLERANCE_MS = 100
LOUDNESS_TOLERANCE_LU = 1.0
TRUE_PEAK_SLACK_DB = 0.3


def _d(x: object) -> dict[str, Any]:
    return cast(dict[str, Any], x or {})


def _mkv_streams(snap: Mapping[str, Any]) -> bool:
    streams: Sequence[Mapping[str, Any]] | None = snap.get("streams")
    if not streams:
        return False
    kinds = [s["kind"] for s in streams]
    if kinds != ["video", "audio", "audio", "subtitle", "subtitle"]:
        return False
    return all(s.get("language") for s in streams if s["kind"] != "video")


def _video_copy(snap: Mapping[str, Any]) -> bool:
    h = _d(snap.get("video_hash"))
    return _d(snap.get("manifest_checks")).get("video_copy") is True and bool(
        h.get("mkv")) and h.get("mkv") == h.get("source")  # fmt: skip


def _duration(snap: Mapping[str, Any]) -> bool:
    d = snap.get("duration_delta_ms")
    return d is not None and abs(int(d)) <= DURATION_TOLERANCE_MS


def _no_unapproved_overlap(snap: Mapping[str, Any]) -> bool:
    if int(snap.get("overlaps", 0)) == 0:
        return True
    accepted = set(cast(list[str], snap.get("accepted_units") or []))
    units = cast(list[str], snap.get("overlap_units") or [])
    return bool(units) and all(f"fit:{u}" in accepted for u in units)


def _source_unchanged(snap: Mapping[str, Any]) -> bool:
    sha = _d(snap.get("source_sha256"))
    return _d(snap.get("manifest_checks")).get("source_unchanged") is True and bool(
        sha.get("now")) and sha.get("now") == sha.get("imported")  # fmt: skip


def _loudness(snap: Mapping[str, Any]) -> bool:
    ld = _d(snap.get("loudness"))
    i, tp = ld.get("output_i"), ld.get("output_tp")
    if i is None or tp is None:
        return False
    if not ld.get("normalized"):  # silent track: nothing to normalize
        return math.isinf(float(i)) and float(i) < 0
    return (abs(float(i) - float(ld["target_i"])) <= LOUDNESS_TOLERANCE_LU
            and float(tp) <= float(ld["target_tp"]) + TRUE_PEAK_SLACK_DB)  # fmt: skip


def evaluate_m5_gate(snap: Mapping[str, Any]) -> dict[str, bool]:
    return {
        "mkv_streams": _mkv_streams(snap),
        "video_copy": _video_copy(snap),
        "duration": _duration(snap),
        "no_unapproved_overlap": _no_unapproved_overlap(snap),
        "no_open_blockers": int(snap.get("open_blockers", 1)) == 0,
        "source_unchanged": _source_unchanged(snap),
        "loudness": _loudness(snap),
    }


def render_markdown(snap: Mapping[str, Any]) -> str:
    checks = evaluate_m5_gate(snap)
    lines = [f"# Gate M5 — job `{snap['job_id']}` (→ {snap['target_locale']})", "",
             "| Check | Estado |", "|---|---|"]  # fmt: skip
    lines += [f"| {k} | {'PASS' if v else 'FAIL'} |" for k, v in checks.items()]
    detail = {"duration_delta_ms": snap.get("duration_delta_ms"),
              "overlaps": snap.get("overlaps"), "loudness": snap.get("loudness"),
              **_d(snap.get("metrics"))}  # fmt: skip
    lines += ["", "## Métricas", "", "```json", json.dumps(detail, indent=1), "```", ""]
    return "\n".join(lines)


def _wall_s(session: Session, task: Task | None) -> float | None:
    if task is None:
        return None
    total = 0.0
    for a in session.scalars(select(TaskAttempt).where(TaskAttempt.task_id == task.id)):
        if a.ended_at:
            delta = datetime.fromisoformat(a.ended_at) - datetime.fromisoformat(a.started_at)
            total += delta.total_seconds()
    return round(total, 2)


def _percentile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, math.ceil(q * len(s)) - 1)], 3)


def _dub_loudness(mkv: Path, audio_pos: int, workdir: Path) -> tuple[float, float]:
    """Loudness of the MKV's dub stream (``audio_pos``-th audio), copied out losslessly first."""
    out = workdir / "dub.mka"
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n", "-i", str(mkv),
            "-map", f"0:a:{audio_pos}", "-c", "copy", str(out)]  # fmt: skip
    proc = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, check=False)
    if proc.returncode != 0:
        raise FFmpegError("ffmpeg", proc.returncode, proc.stderr.decode("utf-8", "replace"))
    stats = measure_loudness(out, -16.0, -1.0, 11.0)  # measurement only: targets unused
    return stats.input_i, stats.input_tp


def collect(
    session: Session, ws: Workspace, job_id: str, export_paths: Sequence[Path],
    export_s: float | None = None,
) -> dict[str, Any]:  # fmt: skip
    job = get_job(session, job_id)
    tasks = job_tasks(session, job.id)
    by_stage = {t.stage: t for t in tasks if t.stage in ("fit", "mix")}
    media = session.get(MediaAsset, job.media_id)
    assert media is not None
    mkv = next((p for p in export_paths if p.suffix == ".mkv"), None)
    manifest_path = next((p for p in export_paths if p.name.endswith(".manifest.json")), None)
    manifest: dict[str, Any] = (json.loads(manifest_path.read_text("utf-8"))
                                if manifest_path is not None else {})  # fmt: skip
    mix = by_stage.get("mix")
    report_path = task_output(session, ws, mix, "dub_report") if mix is not None else None
    report: dict[str, Any] = json.loads(report_path.read_text("utf-8")) if report_path else {}
    target = _d(report.get("loudness"))
    src = Path(media.canonical_path)

    streams: list[dict[str, Any]] | None = None
    hashes: dict[str, str | None] = {"mkv": None, "source": None}
    delta: int | None = None
    loud: dict[str, Any] = {"normalized": target.get("normalized"), "output_i": None,
                            "output_tp": None, "target_i": target.get("target_i"),
                            "target_tp": target.get("target_tp")}  # fmt: skip
    if mkv is not None and mkv.is_file():
        p = probe(mkv)
        streams = [{"kind": str(s.get("codec_type", "")),
                    "language": _d(s.get("tags")).get("language")}
                   for s in raw_streams(p.raw)]  # fmt: skip
        hashes = {"mkv": video_packet_hash(mkv), "source": video_packet_hash(src)}
        audio = [s for s in raw_streams(p.raw) if s.get("codec_type") == "audio"]
        titles = [_d(s.get("tags")).get("title") for s in audio]
        if len(audio) == 2 and DUB_TITLE in titles:
            # found by title, not position: the dub is the default (first) audio stream
            dub = titles.index(DUB_TITLE)
            a, b = stream_duration_ms(audio[1 - dub]), stream_duration_ms(audio[dub])
            delta = None if a is None or b is None else b - a
            with tempfile.TemporaryDirectory() as tmp:
                loud["output_i"], loud["output_tp"] = _dub_loudness(mkv, dub, Path(tmp))

    overlap_units: list[str] = []
    tempos: list[float] = []
    fit_task = by_stage.get("fit")
    if fit_task is not None and fit_task.state == "succeeded":
        placed = [i for i in load_fit(session, ws, fit_task).items
                  if i.status in ("ok", "over_window")]  # fmt: skip
        tempos = [i.tempo for i in placed]
        for cur, nxt in zip(placed, placed[1:], strict=False):
            if cur.placed_start_ms + cur.final_ms > nxt.placed_start_ms:
                overlap_units.append(cur.id)
    refits = [
        json.loads(e.payload_json)
        for e in session.scalars(
            select(JobEvent).where(JobEvent.job_id == job.id, JobEvent.event_type == "refit")
        )
    ]
    issues_open = list_issues(session, job.id)
    accepted = list_issues(session, job.id, "accepted")
    try:
        now = sha256_file(src)
    except OSError:
        now = None
    return {
        "job_id": job.id, "target_locale": job.target_locale, "streams": streams,
        "manifest_checks": manifest.get("checks") or {}, "video_hash": hashes,
        "duration_delta_ms": delta, "overlaps": int(report.get("overlaps", 0)),
        "overlap_units": overlap_units, "accepted_units": [i.unit_key for i in accepted],
        "open_blockers": sum(1 for i in issues_open if i.severity == "blocker"),
        "source_sha256": {"now": now, "imported": media.sha256}, "loudness": loud,
        "metrics": {
            "fit_s": _wall_s(session, fit_task), "mix_s": _wall_s(session, mix),
            "export_s": export_s, "refit_rounds": len(refits),
            "refit_units": sum(int(r.get("items", 0)) for r in refits),
            "tempo_p50": _percentile(tempos, 0.5), "tempo_p90": _percentile(tempos, 0.9),
            "issues_by_code": {c: sum(1 for i in issues_open if i.code == c)
                               for c in sorted({i.code for i in issues_open})},
            "accepted_issues": len(accepted),
        },
    }  # fmt: skip
