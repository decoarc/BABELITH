"""Real persistent TTS runtimes on the GPU (marks gpu, models, slow). User terminal only:

    $env:BABELITH_GPU_TESTS = "1"; uv run pytest tests/integration/test_tts_runtime.py -m gpu -v

No download: weights and a voice (``voices add``) must already be in the user workspace.
``BABELITH_TTS_VOICE`` picks the voice (default ``synth-aiden-ptbr``).
"""

import json
import os
from pathlib import Path

import pytest

from babelith.audio.qa import analyze_wav
from babelith.config.settings import ExecutionSettings
from babelith.engines.registry import load_registry
from babelith.engines.supervisor import EngineRuntime
from babelith.infrastructure.workspace import Workspace
from babelith.voices.profile import load_voice

REPO = Path(__file__).resolve().parents[2]
USER_WS = Path(os.environ.get("LOCALAPPDATA", "")) / "BABELITH"
VOICE = os.environ.get("BABELITH_TTS_VOICE", "synth-aiden-ptbr")

pytestmark = [pytest.mark.gpu, pytest.mark.models, pytest.mark.slow]

TEXT = "Primeiro observe as formas grandes, depois desenhe os detalhes com calma."


def _start(engine_id: str, tmp: Path) -> EngineRuntime:
    if os.environ.get("BABELITH_GPU_TESTS") != "1":
        pytest.skip("defina BABELITH_GPU_TESTS=1 (roda só no terminal do usuário)")
    desc = load_registry(REPO / "config" / "engines.yaml")[engine_id]
    spec = next(iter(desc.models.values()))
    path = USER_WS / "models" / spec.dir
    if not (path / spec.marker).is_file():
        pytest.skip(f"pesos ausentes: {path}")
    ws = Workspace.open(tmp / "ws 明")
    settings = ExecutionSettings(engine_heartbeat_seconds=2, engine_stall_timeout_seconds=600)
    payload = {"model_path": str(path), "model_id": spec.model_id,
               "model_revision": spec.model_revision, "behavior": {}}  # fmt: skip
    return EngineRuntime.start(desc, ws, settings, f"wks_{engine_id}", payload, repo_root=REPO)


def _request(rt: EngineRuntime, tmp: Path, target_ms: int | None) -> dict[str, object]:
    try:
        v = load_voice(USER_WS / "voices", VOICE)
    except Exception:  # noqa: BLE001
        pytest.skip(f"voz {VOICE!r} ausente no workspace do usuário")
    out = tmp / "r.json"
    rt.request({"schema_version": 1, "kind": "tts", "locale": "pt-BR", "seed": 1234,
                "attempt": 0, "params": {}, "out_dir": str(tmp / "takes"),
                "output_path": str(out),
                "voice": {"id": v.id, "reference_wav": v.reference_wav,
                          "reference_text": v.reference_text,
                          "reference_sha256": v.reference_sha256},
                "items": [{"id": "u1", "text": TEXT, "target_ms": target_ms},
                          {"id": "u2", "text": TEXT}]})  # fmt: skip
    return json.loads(out.read_text("utf-8"))


@pytest.mark.parametrize("engine_id", ["omnivoice", "qwen3_tts"])
def test_two_takes_one_load(engine_id: str, tmp_path: Path) -> None:
    rt = _start(engine_id, tmp_path)
    try:
        res = _request(rt, tmp_path, 3000)
        assert res["synthesized"] == 2
        for item in res["items"]:  # type: ignore[union-attr]
            s = analyze_wav(Path(item["wav_path"]))
            assert s.duration_ms > 500 and s.clipped_ratio == 0 and s.silence_ratio < 0.5
        if engine_id == "omnivoice":
            first = analyze_wav(Path(res["items"][0]["wav_path"]))  # type: ignore[index]
            assert abs(first.duration_ms - 3000) < 300  # duration control
        else:
            assert any("target_ms" in w for w in res["warnings"])  # type: ignore[union-attr]
    finally:
        rt.shutdown()
