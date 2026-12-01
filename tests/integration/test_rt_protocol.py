import time
from pathlib import Path

from fixtures.fake_rt import asr_request, msg, recv, recv_until, send, spawn_fake

from babelith.asr.schema import ASRResult


def test_fake_serves_requests_and_stdout_noise_goes_to_stderr(
    tmp_path: Path, wav_16k: Path
) -> None:
    p = spawn_fake()
    send(p, msg("load", "l1", heartbeat_s=0.2, behavior={"pollute_stdout": True}))
    ready = recv_until(p, "ready")
    assert ready["request_id"] == "l1" and ready["payload"]["device"] == "cpu"
    for i in (1, 2):
        out = tmp_path / f"o{i} 明.json"
        send(p, asr_request(f"r{i}", wav_16k, out))
        res = recv_until(p, "result")  # recv() falha se alguma linha não-JSON chegar
        assert res["request_id"] == f"r{i}" and res["payload"]["segments"] == 3
        asr = ASRResult.model_validate_json(out.read_text("utf-8"))
        assert asr.audio_duration_ms == 5000 and [s.end_ms for s in asr.segments] == [
            2000,
            4000,
            5000,
        ]
    send(p, msg("shutdown", "s1"))
    assert recv_until(p, "shutdown")["request_id"] == "s1"
    assert p.wait(10) == 0
    assert p.stderr is not None and b"noise from raw fd 1" in p.stderr.read()


def test_typed_failure_keeps_runtime_alive(tmp_path: Path, wav_16k: Path) -> None:
    p = spawn_fake()
    send(p, msg("load", "l", heartbeat_s=5, behavior={"fail_code_on": {"OOM": 1}}))
    recv_until(p, "ready")
    send(p, asr_request("r1", wav_16k, tmp_path / "a.json"))
    err = recv_until(p, "error")
    assert err["payload"]["code"] == "OOM" and err["request_id"] == "r1"
    send(p, asr_request("r2", wav_16k, tmp_path / "b.json"))
    assert recv_until(p, "result")["request_id"] == "r2"
    send(p, msg("shutdown"))
    assert p.wait(10) == 0


def test_unreadable_audio_is_invalid_input(tmp_path: Path) -> None:
    bad = tmp_path / "x.wav"
    bad.write_bytes(b"nope")
    p = spawn_fake()
    send(p, msg("load", "l", heartbeat_s=5))
    recv_until(p, "ready")
    send(p, asr_request("r1", bad, tmp_path / "o.json"))
    assert recv_until(p, "error")["payload"]["code"] == "INVALID_INPUT"
    send(p, msg("shutdown"))
    p.wait(10)


def test_heartbeat_while_idle() -> None:
    p = spawn_fake()
    send(p, msg("load", "l", heartbeat_s=0.1))
    recv_until(p, "ready")
    t0 = time.monotonic()
    beats = 0
    while beats < 3:
        assert recv(p)["type"] == "heartbeat"
        beats += 1
    assert time.monotonic() - t0 < 2
    send(p, msg("shutdown"))
    p.wait(10)


def test_typed_load_failure_is_reported_then_exits() -> None:
    p = spawn_fake()
    send(p, msg("load", "l", heartbeat_s=5, behavior={"fail_load": "MODEL_NOT_INSTALLED"}))
    err = recv_until(p, "error")
    assert err["payload"]["code"] == "MODEL_NOT_INSTALLED" and err["request_id"] == "l"
    assert p.wait(10) == 3
