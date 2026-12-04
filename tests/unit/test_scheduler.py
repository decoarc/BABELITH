from typing import Any

from babelith.application.worker import choose_batch, load_key
from babelith.engines.contracts import EngineDescriptor
from babelith.infrastructure.db.models import Job, Task

GPU = EngineDescriptor(engine_id="faster_whisper", kind="runtime", stage="asr", gpu=True,
                       runtime="faster_whisper", entry="fw_engine.py")  # fmt: skip
CPU = EngineDescriptor(engine_id="builtin_cpu", kind="builtin", stage="cpu")


def _tj(key: str, prio: int, job_created: str, unit: str, created: str = "t") -> tuple[Any, Any]:
    task = Task(engine_id=key, priority=prio, unit_key=unit, created_at=created)
    seq = int(job_created.replace("-", ""))  # job FIFO is by seq since M6 (ADR 0008 §3)
    return task, Job(created_at=job_created, priority=0, seq=seq)


def _key(t: Task, _j: Job) -> str:
    return t.engine_id


def test_choose_batch_empty() -> None:
    assert choose_batch([], _key) is None


def test_choose_batch_priority_then_job_fifo() -> None:
    ready = [_tj("a", 0, "2026-01-02", "full"), _tj("b", 0, "2026-01-01", "full")]
    assert choose_batch(ready, _key) == "b"  # older job first
    ready.append(_tj("c", 5, "2026-01-03", "full"))
    assert choose_batch(ready, _key) == "c"  # priority beats FIFO


def test_tasks_of_same_job_ordered_by_unit_key() -> None:
    ready = [_tj("x", 0, "2026-01-01", "chunk:0002"), _tj("y", 0, "2026-01-01", "chunk:0000")]
    assert choose_batch(ready, _key) == "y"


def test_different_models_are_different_batches() -> None:
    a = load_key(GPU, {"model": "large-v3", "compute_type": "int8_float16", "beam_size": 5})
    b = load_key(GPU, {"model": "large-v3-turbo", "compute_type": "int8_float16"})
    assert a != b and a.startswith("faster_whisper:")


def test_load_key_ignores_non_load_params() -> None:
    base = {"model": "large-v3", "compute_type": "int8_float16", "device": "cuda"}
    assert load_key(GPU, {**base, "beam_size": 5}) == load_key(GPU, {**base, "beam_size": 1})


def test_builtin_load_key_is_engine_id() -> None:
    assert load_key(CPU, {"target_ms": 1}) == "builtin_cpu"
