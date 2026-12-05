"""Server-sent events from the ``job_event`` log (ADR 0009 §8).

Job events carry ``id:`` (the database id) so a reconnect with ``Last-Event-ID`` resumes; a
cursor more than ``REPLAY_LIMIT`` events behind gets ``event: reset`` and the client reloads by
snapshot. Worker and operation states are id-less snapshots: losing one does not matter.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool

from babelith.api.deps import api_state
from babelith.api.routes.imports import operation_out
from babelith.api.routes.worker import worker_info
from babelith.api.state import ApiState
from babelith.infrastructure.db.models import JobEvent
from babelith.infrastructure.logs import redact

router = APIRouter(tags=["events"])

REPLAY_LIMIT = 1000
PING_S = 15.0


def _frame(event: str, data: Any, event_id: int | None = None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def event_frames(
    st: ApiState, after: int, job_id: str | None, *, limit: int = REPLAY_LIMIT
) -> tuple[list[str], int]:
    """Frames of the job events after ``after`` (optionally of one job) and the new cursor."""
    with st.read() as s:
        q = select(JobEvent).where(JobEvent.id > after)
        if job_id is not None:
            q = q.where(JobEvent.job_id == job_id)
        rows = list(s.scalars(q.order_by(JobEvent.id).limit(limit + 1)))
        if len(rows) > limit:
            last = s.scalar(select(func.max(JobEvent.id))) or after
            return [_frame("reset", {})], int(last)
        frames: list[str] = []
        for e in rows:
            try:
                payload: Any = json.loads(e.payload_json)
            except ValueError:
                payload = {}
            data = {"id": e.id, "job_id": e.job_id, "task_id": e.task_id, "type": e.event_type,
                    "payload": redact(payload), "created_at": e.created_at}  # fmt: skip
            frames.append(_frame("job", data, e.id))
        return frames, (rows[-1].id if rows else after)


def _tail(st: ApiState) -> int:
    with st.read() as s:
        return int(s.scalar(select(func.max(JobEvent.id))) or 0)


async def event_stream(
    st: ApiState,
    last_event_id: str | None,
    job_id: str | None,
    disconnected: Callable[[], Awaitable[bool]],
    *,
    poll_s: float = 1.0,
) -> AsyncIterator[str]:
    if last_event_id is not None and last_event_id.strip().isdigit():
        cursor = int(last_event_id)
    else:
        cursor = await run_in_threadpool(_tail, st)  # no history replay on a fresh connection
    worker = await run_in_threadpool(worker_info, st)
    yield _frame("worker", asdict(worker))
    current_ops, op_seq = st.operations.changed_since(0)
    for op in current_ops:
        yield _frame("operation", operation_out(op).model_dump())
    last_ping = time.monotonic()
    while not await disconnected():
        frames, cursor = await run_in_threadpool(event_frames, st, cursor, job_id)
        for f in frames:
            yield f
        now_worker = await run_in_threadpool(worker_info, st)
        if now_worker != worker:
            worker = now_worker
            yield _frame("worker", asdict(worker))
        ops, op_seq = st.operations.changed_since(op_seq)
        for op in ops:
            yield _frame("operation", operation_out(op).model_dump())
        if time.monotonic() - last_ping >= PING_S:
            last_ping = time.monotonic()
            yield ": ping\n\n"
        await asyncio.sleep(poll_s)


@router.get("/events", response_class=StreamingResponse)
async def events(
    request: Request,
    job: str | None = None,
    last_event_id: str | None = Header(None, alias="Last-Event-ID"),
) -> StreamingResponse:
    gen = event_stream(api_state(request), last_event_id, job, request.is_disconnected)
    headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    return StreamingResponse(gen, media_type="text/event-stream", headers=headers)
