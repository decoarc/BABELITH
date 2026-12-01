import json
import threading
import time
from pathlib import Path
from typing import Any

import psutil
import pytest
from fixtures.fake_rt import wait_dead, write_wav_16k

from babelith.config.settings import ExecutionSettings
from babelith.domain.errors import ErrorCode
from babelith.engines.contracts import EngineDescriptor
from babelith.engines.supervisor import EngineError, EngineRuntime, kill_orphans
from babelith.infrastructure.workspace import Workspace

FAKE_DESC = EngineDescriptor(
    engine_id="fake_asr", kind="runtime", stage="asr", runtime="fake", entry="fake_engine.py",
    launcher="core",
)  # fmt: skip
FAST = ExecutionSettings(engine_heartbeat_seconds=0.2, engine_stall_timeout_seconds=1.0)


def asr_payload(
    audio: Path, out: Path, read_ms: tuple[int, int] = (0, 3_600_000)
) -> dict[str, Any]:
    return {"schema_version": 1, "kind": "transcribe", "audio_path": str(audio),
            "read_ms": list(read_ms), "core_ms": list(read_ms), "language": None,
            "params": {}, "output_path": str(out)}  # fmt: skip


def start(ws: Workspace, behavior: dict[str, Any] | None = None, **kw: Any) -> EngineRuntime:
    return EngineRuntime.start(
        FAKE_DESC, ws, FAST, "wks_t", {"behavior": behavior or {}}, gpu_query=lambda: None, **kw
    )


def test_happy_path_and_stdout_pollution(ws: Workspace, wav_16k: Path) -> None:
    progress: list[float] = []
    with start(ws, {"pollute_stdout": True, "delay_ms": 300}) as rt:
        assert rt.ready_payload["device"] == "cpu"
        for i in range(3):  # um load, vários requests
            out = rt.request(
                asr_payload(wav_16k, ws.tmp_dir / f"o{i}.json"), lambda f, n: progress.append(f)
            )
            assert out["segments"] == 3
        pid = rt.pid
    assert progress and wait_dead(pid)
    assert json.loads(ws.runtimes_registry.read_text("utf-8")) == []


def test_stalled_runtime_times_out(ws: Workspace, wav_16k: Path) -> None:
    rt = start(ws, {"hang_on": 1})
    t0 = time.monotonic()
    with pytest.raises(EngineError) as e:
        rt.request(asr_payload(wav_16k, ws.tmp_dir / "o.json"))
    assert e.value.code is ErrorCode.TIMEOUT and "sem progresso" in e.value.message
    assert 0.9 <= time.monotonic() - t0 < 5
    assert wait_dead(rt.pid)
    rt.shutdown()


def test_frozen_runtime_detected_dead(ws: Workspace, wav_16k: Path) -> None:
    rt = start(ws, {"freeze_on": 1})
    with pytest.raises(EngineError) as e:
        rt.request(asr_payload(wav_16k, ws.tmp_dir / "o.json"))
    assert e.value.code is ErrorCode.UNKNOWN and "heartbeat" in e.value.message
    assert wait_dead(rt.pid)
    rt.shutdown()


def test_crash_reports_exit_and_stderr(ws: Workspace, wav_16k: Path) -> None:
    rt = start(ws, {"crash_on": 1, "pollute_stdout": True})
    with pytest.raises(EngineError) as e:
        rt.request(asr_payload(wav_16k, ws.tmp_dir / "o.json"))
    assert e.value.code is ErrorCode.UNKNOWN and "17" in e.value.message
    assert "noise from raw fd 1" in e.value.stderr_tail
    rt.shutdown()


def test_protocol_corruption_is_invalid_output(ws: Workspace, wav_16k: Path) -> None:
    rt = start(ws, {"corrupt_channel_on": 1})
    with pytest.raises(EngineError) as e:
        rt.request(asr_payload(wav_16k, ws.tmp_dir / "o.json"))
    assert e.value.code is ErrorCode.INVALID_OUTPUT and "não-JSON" in e.value.message
    assert "garbage" not in e.value.message  # a linha pode conter texto da aula
    assert wait_dead(rt.pid)
    rt.shutdown()


def test_typed_engine_error_keeps_runtime(ws: Workspace, wav_16k: Path) -> None:
    with start(ws, {"fail_code_on": {"OOM": 1}}) as rt:
        with pytest.raises(EngineError) as e:
            rt.request(asr_payload(wav_16k, ws.tmp_dir / "a.json"))
        assert e.value.code is ErrorCode.OOM
        assert rt.request(asr_payload(wav_16k, ws.tmp_dir / "b.json"))["segments"] == 3


def test_cancel_kills_tree_and_aborts_request(ws: Workspace, wav_16k: Path) -> None:
    rt = start(ws, {"spawn_grandchild": True, "delay_ms": 10_000})
    gpid = int(rt.ready_payload["grandchild_pid"])
    threading.Timer(0.5, rt.cancel).start()
    with pytest.raises(EngineError) as e:
        rt.request(asr_payload(wav_16k, ws.tmp_dir / "o.json"))
    assert e.value.code is ErrorCode.CANCELLED
    assert wait_dead(gpid) and wait_dead(rt.pid)
    rt.shutdown()


def test_gpu_engine_waits_for_vram_release(ws: Workspace) -> None:
    readings = iter([1000, 3000, 3000, 1000])
    desc = FAKE_DESC.model_copy(update={"gpu": True})
    rt = EngineRuntime.start(desc, ws, FAST, "wks_t", {}, gpu_query=lambda: next(readings),
                             vram_poll_s=0.01)  # fmt: skip
    rt.shutdown()
    assert next(readings, None) is None  # consultou até a liberação


def test_gpu_vram_not_released_blocks(ws: Workspace) -> None:
    desc = FAKE_DESC.model_copy(update={"gpu": True})
    values = iter([1000])
    rt = EngineRuntime.start(desc, ws, FAST, "wks_t", {}, gpu_query=lambda: next(values, 5000),
                             vram_poll_s=0.01, vram_timeout_s=0.2)  # fmt: skip
    with pytest.raises(EngineError) as e:
        rt.shutdown()
    assert e.value.code is ErrorCode.ENGINE_INCOMPATIBLE and "VRAM" in e.value.message


def test_kill_orphans_from_previous_session(ws: Workspace) -> None:
    rt = start(ws)  # supervisor "morre" sem shutdown
    pid = rt.pid
    assert psutil.pid_exists(pid)
    assert kill_orphans(ws) == 1
    assert wait_dead(pid)
    assert json.loads(ws.runtimes_registry.read_text("utf-8")) == []
    assert kill_orphans(ws) == 0


def test_missing_entry_script_is_engine_incompatible(ws: Workspace) -> None:
    desc = FAKE_DESC.model_copy(update={"entry": "nao_existe.py"})
    with pytest.raises(EngineError) as e:
        EngineRuntime.start(desc, ws, FAST, "wks_t", {}, gpu_query=lambda: None)
    assert e.value.code is ErrorCode.ENGINE_INCOMPATIBLE


def test_fake_transcribe_window_absolute_times(ws: Workspace, tmp_path: Path) -> None:
    from babelith.asr.schema import ASRResult

    wav = write_wav_16k(tmp_path / "a 明.wav", 10.0)
    rt = start(ws, {"silent_ms": [[6000, 8000]]})
    try:
        out = tmp_path / "o.json"
        rt.request(asr_payload(wav, out, (3000, 9000)))
        r = ASRResult.model_validate_json(out.read_text("utf-8"))
    finally:
        rt.shutdown()
    assert r.window_ms == (3000, 9000)
    assert r.speech_ms == [(3000, 6000), (8000, 9000)]
    assert [(s.start_ms, s.end_ms) for s in r.segments] == [
        (3000, 4000), (4000, 6000), (8000, 9000)
    ]  # fmt: skip
