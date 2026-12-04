"""Dashboard summary and doctor (ADR 0009 §7)."""

from __future__ import annotations

import time

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from babelith.api.deps import api_state
from babelith.api.schemas import CheckOut, DoctorOut, IssueCounts, SummaryOut
from babelith.doctor.run import run_doctor
from babelith.infrastructure.db.models import Job, MediaAsset, ReviewIssue
from babelith.infrastructure.workspace import workspace_usage_bytes

router = APIRouter(prefix="/system", tags=["system"])

DOCTOR_TTL_S = 300.0
USAGE_TTL_S = 30.0


@router.get("/summary")
def summary(request: Request) -> SummaryOut:
    st = api_state(request)
    with st.read() as s:
        by_state = {str(k): int(v) for k, v in s.execute(
            select(Job.state, func.count()).group_by(Job.state)).all()}  # fmt: skip
        media_count = s.scalar(select(func.count()).select_from(MediaAsset)) or 0
        total_ms = s.scalar(select(func.coalesce(func.sum(MediaAsset.duration_ms), 0))) or 0
        open_by_sev = {str(k): int(v) for k, v in s.execute(
            select(ReviewIssue.severity, func.count()).where(ReviewIssue.status == "open")
            .group_by(ReviewIssue.severity)).all()}  # fmt: skip
    now = time.monotonic()
    if st.usage_cache is None or now - st.usage_cache[0] > USAGE_TTL_S:
        st.usage_cache = (now, workspace_usage_bytes(st.ctx.ws))
    quota_mb = st.ctx.settings.execution.workspace_quota_mb
    return SummaryOut(
        jobs_by_state=by_state, media_count=int(media_count),
        media_hours=round(int(total_ms) / 3_600_000, 2), workspace_bytes=st.usage_cache[1],
        quota_bytes=quota_mb * 1024 * 1024 if quota_mb is not None else None,
        open_issues=IssueCounts(blocker=open_by_sev.get("blocker", 0),
                                warning=open_by_sev.get("warning", 0)),
    )  # fmt: skip


@router.get("/doctor")
def doctor(request: Request, refresh: bool = False) -> DoctorOut:
    st = api_state(request)
    now = time.monotonic()
    if refresh or st.doctor_cache is None or now - st.doctor_cache[0] > DOCTOR_TTL_S:
        report = run_doctor(st.ctx.ws.root, st.ctx.repo_root, include_runtimes=False)
        out = DoctorOut(
            overall=report.overall.value, created_at=report.created_at,
            checks=[CheckOut(id=c.id, status=c.status.value, code=c.code, message=c.message)
                    for c in report.checks],
        )  # fmt: skip
        st.doctor_cache = (now, out)
    return st.doctor_cache[1]
