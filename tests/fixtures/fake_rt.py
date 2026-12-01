"""Raw-pipe helpers to talk to runtimes/fake/fake_engine.py without the supervisor."""

from __future__ import annotations

import json
import subprocess
import sys
import time
import wave
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
FAKE = REPO / "runtimes" / "fake" / "fake_engine.py"


def spawn_fake() -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [sys.executable, str(FAKE)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def msg(msg_type: str, rid: str | None = None, **payload: Any) -> dict[str, Any]:
    return {"protocol_version": 1, "request_id": rid, "type": msg_type, "payload": payload}


def send(p: subprocess.Popen[bytes], m: dict[str, Any]) -> None:
    assert p.stdin is not None
    p.stdin.write((json.dumps(m, ensure_ascii=False) + "\n").encode("utf-8"))
    p.stdin.flush()


def recv(p: subprocess.Popen[bytes]) -> dict[str, Any]:
    assert p.stdout is not None
    line = p.stdout.readline()
    assert line, "canal fechado"
    return json.loads(line.decode("utf-8"))  # falha o teste se vier linha não-JSON


def recv_until(p: subprocess.Popen[bytes], msg_type: str) -> dict[str, Any]:
    while True:
        m = recv(p)
        if m["type"] == msg_type:
            return m
        assert m["type"] in {"heartbeat", "progress"}, m


def asr_request(
    rid: str, audio: Path, out: Path, read_ms: tuple[int, int] = (0, 3_600_000)
) -> dict[str, Any]:
    return msg("request", rid, schema_version=1, kind="transcribe", audio_path=str(audio),
               read_ms=list(read_ms), core_ms=list(read_ms), language=None, params={},
               output_path=str(out))  # fmt: skip


def write_wav_16k(path: Path, seconds: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(16000 * seconds)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * n)
    return path


@pytest.fixture(scope="session")
def wav_16k(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return write_wav_16k(tmp_path_factory.mktemp("wav") / "fala 明 5s.wav", 5.0)


def wait_dead(pid: int, timeout_s: float = 10) -> bool:
    import psutil

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if not psutil.pid_exists(pid):
            return True
        try:
            if psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(0.05)
    return False
