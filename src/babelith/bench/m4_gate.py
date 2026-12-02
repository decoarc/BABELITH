"""M4 gate evaluation (spec §13, ADR 0006): PT-BR dub preview of real EN/ZH lessons.

``collect_snapshot`` reads one dubbing job (plus the exported preview WAV and the unit edited
by the gate runner); ``evaluate_m4_gate`` is pure. Lesson text is used in memory to re-check
the adaptation rules but never written to the report. Meaning is reviewed by a human in
``scripts/m4/review_sheet.py``; the voice in ``scripts/m4/compare_tts.py``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from babelith.application.edits import job_utterances
from babelith.application.exports import task_output
from babelith.application.issues import list_issues
from babelith.application.jobs import get_job, job_tasks
from babelith.audio.qa import analyze_wav
from babelith.dub.adapt_validate import validate_adaptation
from babelith.dub.doc import DubDoc
from babelith.dub.takes import TakesDoc
from babelith.infrastructure.workspace import Workspace

PREVIEW_TOLERANCE_MS = 50
PREVIEW_SR = 48_000


def _no_tts_failed(snap: Mapping[str, Any]) -> bool:
    return int(snap["report"].get("tts_failed", 1)) == 0 and not any(
        i["code"] == "TTS_FAILED" for i in snap["issues"]
    )


def _preview_duration(snap: Mapping[str, Any]) -> bool:
    p = snap.get("preview")
    if not p:
        return False
    return (
        int(p["sample_rate"]) == PREVIEW_SR
        and abs(int(p["duration_ms"]) - int(snap["audio_duration_ms"])) <= PREVIEW_TOLERANCE_MS
    )


def _edit_synthesized_one(snap: Mapping[str, Any]) -> bool:
    edit = snap.get("edit")
    return edit is not None and int(edit["synthesized"]) == 1


def _adaptation_rules(snap: Mapping[str, Any]) -> bool:
    """Every ``adapted`` unit still passes the validator (manual edits are never judged)."""
    known: Sequence[str] = snap.get("glossary_terms") or []
    rate, tol = float(snap["rate_sps"]), float(snap.get("tolerance", 1.05))
    for u in snap["units"]:
        if u["adaptation_status"] != "adapted":
            continue
        low = str(u["translated_text"]).lower()
        terms = [t for t in known if t.lower() in low]
        v = validate_adaptation(u["translated_text"], u["dub_text"], terms, int(u["budget_ms"]),
                                rate, tol, known)  # fmt: skip
        if not v.ok:
            return False
    return True


def evaluate_m4_gate(snap: Mapping[str, Any]) -> dict[str, bool]:
    return {
        "no_tts_failed": _no_tts_failed(snap),
        "preview_duration": _preview_duration(snap),
        "edit_synthesized_one": _edit_synthesized_one(snap),
        "adaptation_rules": _adaptation_rules(snap),
    }


def gate_metrics(snap: Mapping[str, Any]) -> dict[str, Any]:
    edit: Mapping[str, Any] = snap.get("edit") or {}
    return {
        "report": snap["report"],
        "issues_by_code": {c: sum(1 for i in snap["issues"] if i["code"] == c)
                           for c in sorted({i["code"] for i in snap["issues"]})},
        "preview": snap.get("preview"), "edit_synthesized": edit.get("synthesized"),
    }  # fmt: skip


def render_markdown(
    snap: Mapping[str, Any], checks: Mapping[str, bool], metrics: Mapping[str, Any]
) -> str:
    lines = [f"# Gate M4 — job `{snap['job_id']}` (→ {snap['target_locale']})", "",
             "| Check | Estado |", "|---|---|"]  # fmt: skip
    lines += [f"| {k} | {'PASS' if v else 'FAIL'} |" for k, v in checks.items()]
    lines += ["", "## Métricas", "", "```json", json.dumps(metrics, indent=1), "```", ""]
    return "\n".join(lines)


def _edited_batch_synthesized(
    session: Session, ws: Workspace, job_id: str, unit_id: str
) -> int | None:
    for t in job_tasks(session, job_id):
        if t.stage != "tts" or t.state != "succeeded":
            continue
        path = task_output(session, ws, t, "takes")
        if path is None:
            continue
        doc = TakesDoc.model_validate_json(path.read_text("utf-8"))
        if any(k.id == unit_id for k in doc.takes):
            return doc.synthesized
    return None


def collect_snapshot(
    session: Session,
    ws: Workspace,
    job_id: str,
    preview_path: Path | None = None,
    edited_unit: str | None = None,
) -> dict[str, Any]:
    job = get_job(session, job_id)
    tasks = job_tasks(session, job.id)
    prev = next((t for t in tasks if t.stage == "build_dub_preview"), None)
    report_path = task_output(session, ws, prev, "dub_report") if prev is not None else None
    report: dict[str, Any] = json.loads(report_path.read_text("utf-8")) if report_path else {}
    if preview_path is None and prev is not None:
        preview_path = task_output(session, ws, prev, "dub_preview")
    preview = None
    if preview_path is not None and preview_path.is_file():
        s = analyze_wav(preview_path)
        preview = {"duration_ms": s.duration_ms, "sample_rate": s.sample_rate}
    units: list[dict[str, Any]] = []
    for t in sorted((t for t in tasks if t.stage == "adapt"), key=lambda t: t.unit_key):
        path = task_output(session, ws, t, "dub")
        if path is not None:
            doc = DubDoc.model_validate_json(path.read_text("utf-8"))
            units += [u.model_dump() for u in doc.units]
    utterances = job_utterances(session, ws, job)
    snap_json: dict[str, Any] = json.loads(job.profile_snapshot_json)
    glossary = snap_json.get("glossary")
    adapt_params = snap_json.get("profile", {}).get("params", {}).get("adapt", {})
    edit: dict[str, Any] | None = None
    if edited_unit is not None:
        n = _edited_batch_synthesized(session, ws, job.id, edited_unit)
        edit = None if n is None else {"unit_id": edited_unit, "synthesized": n}
    return {
        "job_id": job.id, "target_locale": job.target_locale,
        "audio_duration_ms": utterances.audio_duration_ms, "rate_sps": utterances.rate_sps,
        "tolerance": float(adapt_params.get("tolerance", 1.05)),
        "glossary_terms": [e["preferred"] for e in glossary["entries"]] if glossary else [],
        "units": units, "report": report,
        "issues": [{"code": i.code, "severity": i.severity} for i in list_issues(session, job.id)],
        "preview": preview, "edit": edit,
    }  # fmt: skip
