"""M2 gate evaluation (spec §13): a ≥ 3 h lesson interrupted twice and resumed.

``collect_snapshot`` reads one job from the workspace; ``evaluate_gate`` is pure. Lesson text
is used in memory to re-run the detectors but never written to the report.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from babelith.application.exports import task_output
from babelith.application.issues import list_issues
from babelith.application.jobs import get_job, job_tasks
from babelith.asr.chunking import ChunkPlan
from babelith.asr.hallucination import HallucinationFlag, flag_segments, load_phantom_phrases
from babelith.asr.schema import ASRSegment
from babelith.asr.transcript import TranscriptDoc
from babelith.infrastructure.db.models import Chunk, JobEvent, TaskAttempt
from babelith.infrastructure.workspace import Workspace

PHANTOMS = Path(__file__).resolve().parents[3] / "config" / "asr" / "phantom_phrases.yaml"
_TS = re.compile(r"(\d\d):(\d\d):(\d\d),(\d{3}) --> (\d\d):(\d\d):(\d\d),(\d{3})")
_LOOP_FLAGS = {HallucinationFlag.REPEAT, HallucinationFlag.COMPRESSION}


def _ms(h: str, m: str, s: str, ms: str) -> int:
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms)


def _coverage(snap: Mapping[str, Any]) -> bool:
    cores = sorted(tuple(c["core"]) for c in snap["chunks"])
    if not cores or cores[0][0] != 0 or cores[-1][1] != snap["duration_ms"]:
        return False
    return all(a[1] == b[0] and a[0] < a[1] for a, b in zip(cores, cores[1:], strict=False))


def _no_chunk_repeated(snap: Mapping[str, Any]) -> bool:
    by_unit: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in snap["attempts"]:
        by_unit[a["unit_key"]].append(a)
    if {f"chunk:{c['ordinal']:04d}" for c in snap["chunks"]} != set(by_unit):
        return False
    for attempts in by_unit.values():
        ordered = sorted(attempts, key=lambda a: a["started_at"])
        statuses = [a["status"] for a in ordered]
        # exactly one success, and it is the last attempt: nothing ran after a valid chunk
        if statuses.count("succeeded") != 1 or statuses[-1] != "succeeded":
            return False
    return True


def _kills(snap: Mapping[str, Any]) -> bool:
    sessions = {a["worker_session_id"] for a in snap["attempts"] if a["status"] == "interrupted"}
    return len(sessions) >= 2


def _loads_once(snap: Mapping[str, Any]) -> bool:
    per = Counter(load["worker_session_id"] for load in snap["asr_loads"])
    return bool(per) and all(n == 1 for n in per.values())


def _issue_starts(snap: Mapping[str, Any]) -> set[int]:
    return {
        int(i["start_ms"])
        for i in snap["issues"]
        if i["code"] == "ASR_SUSPECT_HALLUCINATION" and i["start_ms"] is not None
    }


def _no_unflagged_loops(snap: Mapping[str, Any], phantoms: Mapping[str, list[str]]) -> bool:
    segs = [ASRSegment(start_ms=s["start_ms"], end_ms=s["end_ms"], text=s["text"])
            for s in snap["segments"]]  # fmt: skip
    found = flag_segments(segs, snap["locale"], phantoms)
    looped = {segs[i].start_ms for i, fl in found.items() if _LOOP_FLAGS & set(fl)}
    looped |= {s["start_ms"] for s in snap["segments"]
               if {f.value for f in _LOOP_FLAGS} & set(s["flags"])}  # fmt: skip
    return looped <= _issue_starts(snap)


def _silence_has_issue(snap: Mapping[str, Any]) -> bool:
    silent = {
        s["start_ms"]
        for s in snap["segments"]
        if s["excluded"] or HallucinationFlag.TEXT_IN_SILENCE.value in s["flags"]
    }
    return silent <= _issue_starts(snap)


def _srt_valid(snap: Mapping[str, Any]) -> bool:
    cues = [m.groups() for m in _TS.finditer(snap["srt"])]
    prev = -1
    for g in cues:
        start, end = _ms(*g[:4]), _ms(*g[4:])
        if end <= start or start < prev or start < snap["timeline_offset_ms"]:
            return False
        prev = start
    return True


def evaluate_gate(
    snap: Mapping[str, Any], phantoms: Mapping[str, list[str]] | None = None
) -> dict[str, bool]:
    ph = phantoms if phantoms is not None else load_phantom_phrases(PHANTOMS)
    return {
        "coverage": _coverage(snap),
        "no_chunk_repeated": _no_chunk_repeated(snap),
        "kills_observed_ge_2": _kills(snap),
        "asr_load_once_per_worker_session": _loads_once(snap),
        "zero_unflagged_loops": _no_unflagged_loops(snap, ph),
        "no_text_in_silence_without_issue": _silence_has_issue(snap),
        "srt_valid": _srt_valid(snap),
    }


# ------------------------------------------------------------------------ workspace side
def collect_snapshot(session: Session, ws: Workspace, job_id: str) -> dict[str, Any]:
    job = get_job(session, job_id)
    tasks = job_tasks(session, job.id)
    by_stage = {t.stage: t for t in tasks if t.unit_key == "full"}
    asr = [t for t in tasks if t.stage == "asr"]
    plan_path = task_output(session, ws, by_stage["plan_chunks"], "chunk_plan")
    doc_path = task_output(session, ws, by_stage["merge_transcript"], "transcript")
    srt_path = task_output(session, ws, by_stage["merge_transcript"], "srt_source")
    if plan_path is None or doc_path is None or srt_path is None:
        raise ValueError("job sem plano/transcrição: o gate exige um job concluído")
    plan = ChunkPlan.from_json(plan_path.read_text("utf-8"))
    doc = TranscriptDoc.model_validate_json(doc_path.read_text("utf-8"))
    kinds = {c.ordinal: c.boundary for c in plan.chunks}
    chunks = session.scalars(select(Chunk).where(Chunk.job_id == job.id)).all()
    attempts = [
        {"unit_key": t.unit_key, "status": a.status, "worker_session_id": a.worker_session_id,
         "started_at": a.started_at, "ended_at": a.ended_at,
         "metrics": json.loads(a.metrics_json or "{}")}
        for t in asr
        for a in session.scalars(select(TaskAttempt).where(TaskAttempt.task_id == t.id))
    ]  # fmt: skip
    asr_engine = asr[0].engine_id if asr else None
    loads = [
        json.loads(e.payload_json)
        for e in session.scalars(
            select(JobEvent).where(
                JobEvent.job_id == job.id, JobEvent.event_type == "engine_loaded"
            )  # fmt: skip
        )
    ]
    return {
        "job_id": job.id,
        "duration_ms": doc.duration_ms,
        "timeline_offset_ms": doc.timeline_offset_ms,
        "locale": doc.locale,
        "chunks": [
            {
                "ordinal": c.ordinal,
                "core": [c.core_start_ms, c.core_end_ms],
                "read": [c.read_start_ms, c.read_end_ms],
                "boundary": kinds.get(c.ordinal),
            }
            for c in sorted(chunks, key=lambda c: c.ordinal)
        ],  # fmt: skip
        "attempts": attempts,
        "asr_loads": [ld for ld in loads if ld.get("engine_id") == asr_engine],
        "segments": [
            {
                "start_ms": s.start_ms,
                "end_ms": s.end_ms,
                "text": s.text_raw,
                "flags": s.flags,
                "excluded": s.excluded,
            }
            for s in doc.segments
        ],  # fmt: skip
        "issues": [{"code": i.code, "start_ms": i.start_ms} for i in list_issues(session, job.id)],
        "srt": srt_path.read_text("utf-8"),
    }


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return round(statistics.quantiles(values, n=100, method="inclusive")[int(q) - 1], 4)


def gate_metrics(snap: Mapping[str, Any], vram_peak_mb: int | None = None) -> dict[str, Any]:
    """Numbers for the report; nothing here carries lesson text."""
    ok = [a for a in snap["attempts"] if a["status"] == "succeeded"]
    rtf = [float(a["metrics"]["rtf_chunk"]) for a in ok if "rtf_chunk" in a["metrics"]]
    infer = sum(float(a["metrics"].get("infer_s", 0.0)) for a in ok)
    flags: Counter[str] = Counter(f for s in snap["segments"] for f in s["flags"])
    hours = snap["duration_ms"] / 3_600_000
    return {
        "duration_h": round(hours, 3),
        "chunks": len(snap["chunks"]),
        "boundaries": dict(Counter(str(c["boundary"]) for c in snap["chunks"])),
        "attempts_by_status": dict(Counter(a["status"] for a in snap["attempts"])),
        "worker_sessions": len({a["worker_session_id"] for a in snap["attempts"]}),
        "asr_loads": len(snap["asr_loads"]),
        "load_s": [ld.get("load_s") for ld in snap["asr_loads"]],
        "asr_infer_s": round(infer, 1),
        "rtf_asr_infer": round(infer / (snap["duration_ms"] / 1000), 4) if infer else None,
        "rtf_chunk_p50": _pct(rtf, 50),
        "rtf_chunk_p95": _pct(rtf, 95),
        "segments": len(snap["segments"]),
        "excluded_segments": sum(1 for s in snap["segments"] if s["excluded"]),
        "flags": dict(flags),
        "issues": dict(Counter(i["code"] for i in snap["issues"])),
        "vram_peak_mb": vram_peak_mb,
    }


def render_markdown(job_id: str, checks: Mapping[str, bool], metrics: Mapping[str, Any]) -> str:
    lines = [f"# Gate M2 — job `{job_id}`", "", "| Check | Estado |", "|---|---|"]
    lines += [f"| {k} | {'PASS' if v else 'FAIL'} |" for k, v in checks.items()]
    lines += ["", "## Métricas", "", "```json", json.dumps(metrics, indent=1), "```", ""]
    return "\n".join(lines)
