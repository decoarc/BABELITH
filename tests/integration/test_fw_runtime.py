"""Real faster-whisper runtime, tiny model on CPU (marks: models, slow). No download: the
weights must already be in the user workspace (M0); otherwise the test is skipped."""

import os
import subprocess
from pathlib import Path

import pytest

from babelith.asr.schema import ASRResult, LanguageDetectResult
from babelith.config.settings import ExecutionSettings
from babelith.engines.registry import load_registry
from babelith.engines.supervisor import EngineRuntime
from babelith.infrastructure.workspace import Workspace

REPO = Path(__file__).resolve().parents[2]
USER_WS = Path(os.environ.get("LOCALAPPDATA", "")) / "BABELITH"
TINY = USER_WS / "models" / "faster-whisper-tiny"
EN_SAMPLE = REPO / "vids" / "01 Intro and Lineart.mp4"

pytestmark = [pytest.mark.models, pytest.mark.slow, pytest.mark.ffmpeg]


def _wav(src_args: list[str], out: Path) -> Path:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-n", *src_args,
         "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out)],
        check=True,
    )  # fmt: skip
    return out


@pytest.fixture
def runtime(tmp_path: Path):
    if not (TINY / "model.bin").is_file():
        pytest.skip(f"pesos ausentes: {TINY}")
    desc = load_registry(REPO / "config" / "engines.yaml")["faster_whisper"]
    ws = Workspace.open(tmp_path / "ws 明")
    settings = ExecutionSettings(engine_heartbeat_seconds=2, engine_stall_timeout_seconds=120)
    payload = {"model_path": str(TINY), "model_id": "faster-whisper-tiny",
               "model_revision": "d90ca5fe260221311c53c58e660288d3deb8d356",
               "device": "cpu", "compute_type": "int8", "behavior": {}}  # fmt: skip
    rt = EngineRuntime.start(desc, ws, settings, "wks_fw", payload, repo_root=REPO,
                             gpu_query=lambda: None)  # fmt: skip
    yield rt
    rt.shutdown()


def _req(audio: Path, out: Path, read: tuple[int, int]) -> dict[str, object]:
    return {"schema_version": 1, "kind": "transcribe", "audio_path": str(audio),
            "read_ms": list(read), "core_ms": list(read), "language": "en",
            "params": {"beam_size": 1}, "output_path": str(out)}  # fmt: skip


def test_two_windows_one_load_absolute_times(runtime: EngineRuntime, tmp_path: Path) -> None:
    if not EN_SAMPLE.is_file():
        pytest.skip(f"amostra ausente: {EN_SAMPLE}")
    wav = _wav(["-ss", "60", "-t", "60", "-i", str(EN_SAMPLE)], tmp_path / "en.wav")
    assert runtime.ready_payload["load_s"] >= 0 and runtime.ready_payload["device"] == "cpu"
    results = []
    for i, read in enumerate(((0, 30_000), (30_000, 60_000))):
        out = tmp_path / f"o{i}.json"
        runtime.request(_req(wav, out, read))
        r = ASRResult.model_validate_json(out.read_text("utf-8"))
        assert r.window_ms == read and r.speech_ms
        assert all(read[0] <= s.start_ms <= s.end_ms <= read[1] for s in r.segments)
        results.append(r)
    assert any(r.segments for r in results)
    det_out = tmp_path / "det.json"
    runtime.request({"schema_version": 1, "kind": "detect_language", "audio_path": str(wav),
                     "samples_ms": [[0, 30_000]], "output_path": str(det_out)})  # fmt: skip
    det = LanguageDetectResult.model_validate_json(det_out.read_text("utf-8"))
    assert det.samples[0].language == "en"


def test_silence_window_is_empty(runtime: EngineRuntime, tmp_path: Path) -> None:
    wav = _wav(["-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono:d=20"], tmp_path / "s.wav")
    out = tmp_path / "s.json"
    runtime.request(_req(wav, out, (0, 20_000)))
    r = ASRResult.model_validate_json(out.read_text("utf-8"))
    assert r.segments == [] and r.speech_ms == []
