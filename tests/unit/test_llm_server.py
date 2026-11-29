import sys
from pathlib import Path

import psutil
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "m0"))

from llm_server import LlamaServer, LlamaServerError, free_port  # noqa: E402

from babelith.llm.client import LocalLLMClient  # noqa: E402

FAKE = REPO / "tests" / "fixtures" / "fake_llama_server.py"


def test_server_starts_serves_and_is_killed(tmp_path: Path):
    port = free_port()
    cmd = [sys.executable, str(FAKE), "--port", str(port)]
    with LlamaServer(Path("x.gguf"), tmp_path / "srv.log", port=port, cmd=cmd) as srv:
        pid = srv.pid
        assert srv.base_url == f"http://127.0.0.1:{port}"
        assert (
            LocalLLMClient(srv.base_url, "m").chat([{"role": "user", "content": "oi"}]) == "echo:oi"
        )
    assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE


def test_server_that_dies_raises_with_log(tmp_path: Path):
    cmd = [sys.executable, "-c", "import sys; sys.stderr.write('bad gguf'); sys.exit(1)"]
    with (
        pytest.raises(LlamaServerError) as e,
        LlamaServer(Path("x.gguf"), tmp_path / "srv.log", port=free_port(), cmd=cmd),
    ):
        pass
    assert "bad gguf" in str(e.value)


def test_default_command_binds_loopback(tmp_path: Path):
    srv = LlamaServer(Path("m.gguf"), tmp_path / "l.log", port=8099, exe=Path("llama-server.exe"))
    cmd = srv.command()
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1" and cmd[cmd.index("--port") + 1] == "8099"
    assert cmd[cmd.index("-m") + 1] == "m.gguf"
