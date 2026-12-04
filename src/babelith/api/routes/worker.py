"""Worker status and control (ADR 0009 §5)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Request

from babelith.api.errors import ApiError
from babelith.api.schemas import WorkerOut
from babelith.api.state import ApiState
from babelith.ui.supervisor import WorkerInfo, WorkerSupervisor, observe

router = APIRouter(tags=["worker"])


def _state(request: Request) -> ApiState:
    return request.app.state.api


def worker_info(state: ApiState) -> WorkerInfo:
    return state.supervisor.info() if state.supervisor is not None else observe(state.ctx.ws)


def _supervisor(state: ApiState) -> WorkerSupervisor:
    if state.supervisor is None:
        raise ApiError(503, "NO_SUPERVISOR", "este servidor não controla o worker")
    return state.supervisor


@router.get("/worker")
def get_worker(request: Request) -> WorkerOut:
    return WorkerOut(**asdict(worker_info(_state(request))))


@router.post("/worker/start")
def start_worker(request: Request) -> WorkerOut:
    return WorkerOut(**asdict(_supervisor(_state(request)).start()))


@router.post("/worker/stop")
def stop_worker(request: Request) -> WorkerOut:
    return WorkerOut(**asdict(_supervisor(_state(request)).stop()))
