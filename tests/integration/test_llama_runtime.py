"""Real llama.cpp adaptation runtime on the GPU (marks gpu, models, slow). User terminal only:

    $env:BABELITH_GPU_TESTS = "1"; uv run pytest tests/integration/test_llama_runtime.py -m gpu -v

No download: the GGUF and llama-server must already be in the user workspace (M0).
"""

import json
import os
from pathlib import Path

import pytest

from babelith.config.settings import ExecutionSettings
from babelith.dub.adapt_validate import validate_adaptation
from babelith.engines.registry import load_registry
from babelith.engines.supervisor import EngineRuntime
from babelith.infrastructure.workspace import Workspace
from babelith.llm.server import default_exe

REPO = Path(__file__).resolve().parents[2]
USER_WS = Path(os.environ.get("LOCALAPPDATA", "")) / "BABELITH"
MODEL = os.environ.get("BABELITH_ADAPT_MODEL", "qwen3.5-9b-q4km")

pytestmark = [pytest.mark.gpu, pytest.mark.models, pytest.mark.slow]

TR = ("Então, primeiro observe com calma as formas principais e depois desenhe os detalhes "
      "com um pincel de 30 pixels, mas não feche a camada.")  # fmt: skip


@pytest.fixture
def runtime(tmp_path: Path):
    if os.environ.get("BABELITH_GPU_TESTS") != "1":
        pytest.skip("defina BABELITH_GPU_TESTS=1 (roda só no terminal do usuário)")
    desc = load_registry(REPO / "config" / "engines.yaml")["llama_adapt"]
    spec = desc.models[MODEL]
    path = USER_WS / "models" / spec.dir
    if not (path / spec.marker).is_file() or not default_exe().is_file():
        pytest.skip(f"GGUF ou llama-server ausente: {path}")
    ws = Workspace.open(tmp_path / "ws 明")
    settings = ExecutionSettings(engine_heartbeat_seconds=2, engine_stall_timeout_seconds=600)
    payload = {"model_path": str(path), "model_id": spec.model_id,
               "model_revision": spec.model_revision, "ctx": 8192, "n_gpu_layers": 99,
               "behavior": {}}  # fmt: skip
    rt = EngineRuntime.start(desc, ws, settings, "wks_llama", payload, repo_root=REPO)
    yield rt
    rt.shutdown()


def test_adapts_and_keeps_rules(runtime: EngineRuntime, tmp_path: Path) -> None:
    out = tmp_path / "a.json"
    runtime.request({"schema_version": 1, "kind": "adapt", "target_locale": "pt-BR",
                     "attempt": 0, "output_path": str(out),
                     "params": {"prompt": "adaptation_v2", "temperature": 0.2, "seed": 1234},
                     "units": [{"id": "u1", "source_text": "先看大形，再画细节。",
                                "translated_text": TR, "target_syllables": 22,
                                "glossary_terms": []}]})  # fmt: skip
    res = json.loads(out.read_text("utf-8"))
    assert res["structure_error"] is None and [u["id"] for u in res["units"]] == ["u1"]
    v = validate_adaptation(TR, res["units"][0]["dub_text"], [], 22 * 1000 // 5, 5.5, 1.3)
    assert not {"NUMBERS", "NEGATION", "EMPTY", "WRONG_LANGUAGE"} & set(v.reasons), v.reasons
