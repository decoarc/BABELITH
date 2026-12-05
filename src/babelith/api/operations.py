"""Long server-side actions (import, export) as in-memory operations (ADR 0009 §7).

They are lost if the server restarts, which is fine: import and export are idempotent and an
export never leaves a partial group (M5).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from babelith.api.errors import ApiError
from babelith.domain.errors import BabelithError
from babelith.domain.ids import new_id, utcnow_iso

log = logging.getLogger(__name__)

OperationKind = Literal["import", "export"]
OperationState = Literal["running", "succeeded", "failed"]


@dataclass
class Operation:
    id: str
    kind: OperationKind
    state: OperationState = "running"
    done: int = 0
    total: int | None = None
    result: dict[str, Any] | None = None
    error: dict[str, str] | None = None
    started_at: str = field(default_factory=utcnow_iso)
    finished_at: str | None = None
    seq: int = 0  # registry change counter at the last update (for the event stream)


class OperationRegistry:
    def __init__(self) -> None:
        self._ops: dict[str, Operation] = {}
        self._lock = threading.Lock()
        self._seq = 0

    def _touch(self, op: Operation) -> None:
        self._seq += 1
        op.seq = self._seq

    def update(self, op: Operation, *, done: int | None = None, total: int | None = None) -> None:
        with self._lock:
            if done is not None:
                op.done = done
            if total is not None:
                op.total = total
            self._touch(op)

    def submit(self, kind: OperationKind, fn: Callable[[Operation], dict[str, Any]]) -> Operation:
        with self._lock:
            if any(o.kind == kind and o.state == "running" for o in self._ops.values()):
                what = "importação" if kind == "import" else "exportação"
                raise ApiError(409, "OPERATION_BUSY", f"já existe uma {what} em andamento")
            op = Operation(id=new_id("op"), kind=kind)
            self._ops[op.id] = op
            self._touch(op)
        threading.Thread(target=self._run, args=(op, fn), daemon=True,
                         name=f"op-{kind}").start()  # fmt: skip
        return self.snapshot(op.id) or op

    def _run(self, op: Operation, fn: Callable[[Operation], dict[str, Any]]) -> None:
        try:
            result = fn(op)
        except BabelithError as e:
            code = "CONFLICT" if e.details.get("exit") == 5 else str(e.code)
            self._finish(op, "failed", error={"code": code, "message": e.message})
        except ApiError as e:
            self._finish(op, "failed", error={"code": e.code, "message": e.message})
        except Exception as e:  # keep the server up; details go to the log only
            log.error("operação falhou", extra={"op": op.id, "err": type(e).__name__})
            self._finish(op, "failed", error={"code": "INTERNAL",
                                              "message": "erro interno; veja os logs"})  # fmt: skip
        else:
            self._finish(op, "succeeded", result=result)

    def _finish(self, op: Operation, state: OperationState, *, result: dict[str, Any] | None = None,
                error: dict[str, str] | None = None) -> None:  # fmt: skip
        with self._lock:
            op.state, op.result, op.error, op.finished_at = state, result, error, utcnow_iso()
            self._touch(op)

    def snapshot(self, op_id: str) -> Operation | None:
        with self._lock:
            op = self._ops.get(op_id)
            return replace(op) if op is not None else None

    def get(self, op_id: str) -> Operation | None:
        return self.snapshot(op_id)

    def changed_since(self, seq: int) -> tuple[list[Operation], int]:
        """Copies of the operations updated after ``seq`` and the current counter."""
        with self._lock:
            return [replace(o) for o in self._ops.values() if o.seq > seq], self._seq
