"""Real Hy-MT2 runtime on the GPU (marks gpu, models, slow). Runs only in the user's terminal:

    $env:BABELITH_GPU_TESTS = "1"; uv run pytest tests/integration/test_hy_runtime.py -m gpu -v

No download: the weights must already be in the user workspace (M0); otherwise it is skipped.
"""

import json
import os
from pathlib import Path

import pytest

from babelith.config.settings import ExecutionSettings
from babelith.engines.registry import load_registry
from babelith.engines.supervisor import EngineRuntime
from babelith.infrastructure.workspace import Workspace
from babelith.translate.validate import validate_unit

REPO = Path(__file__).resolve().parents[2]
USER_WS = Path(os.environ.get("LOCALAPPDATA", "")) / "BABELITH"
MODEL = os.environ.get("BABELITH_HY_MODEL", "hy-mt2-1.8b")

pytestmark = [pytest.mark.gpu, pytest.mark.models, pytest.mark.slow]

UNITS = [
    ("sen_00000", "zh-CN", "先画线稿，然后把明暗交界线找出来。"),
    ("sen_00001", "zh-CN", "这里我们用3个大的色块来表现色温的变化。"),
    ("sen_00002", "en", "Start with a quick gesture drawing, about 30 seconds."),
]


@pytest.fixture
def runtime(tmp_path: Path):
    if os.environ.get("BABELITH_GPU_TESTS") != "1":
        pytest.skip("defina BABELITH_GPU_TESTS=1 (roda só no terminal do usuário)")
    desc = load_registry(REPO / "config" / "engines.yaml")["hy_mt2"]
    spec = desc.models[MODEL]
    path = USER_WS / "models" / spec.dir
    if not (path / spec.marker).is_file():
        pytest.skip(f"pesos ausentes: {path}")
    ws = Workspace.open(tmp_path / "ws 明")
    settings = ExecutionSettings(engine_heartbeat_seconds=2, engine_stall_timeout_seconds=600)
    payload = {"model_path": str(path), "model_id": spec.model_id,
               "model_revision": spec.model_revision,
               "quantization": "nf4" if MODEL == "hy-mt2-7b" else "none",
               "behavior": {}}  # fmt: skip
    rt = EngineRuntime.start(desc, ws, settings, "wks_hy", payload, repo_root=REPO)
    yield rt
    rt.shutdown()


def test_translate_batches_one_load(runtime: EngineRuntime, tmp_path: Path) -> None:
    glossary = [{"source": "线稿", "preferred": "lineart (desenho de linhas)"},
                {"source": "色温", "preferred": "temperatura de cor"}]  # fmt: skip
    for src in ("zh-CN", "en"):
        units = [{"id": i, "text": t, "context_before": [], "context_after": []}
                 for i, loc, t in UNITS if loc == src]  # fmt: skip
        out = tmp_path / f"{src}.json"
        runtime.request({"schema_version": 1, "kind": "translate", "source_locale": src,
                         "target_locale": "pt-BR", "units": units, "glossary": glossary,
                         "params": {"batch_size": 8, "max_new_tokens": 256, "seed": 1234},
                         "attempt": 0, "output_path": str(out)})  # fmt: skip
        res = json.loads(out.read_text("utf-8"))
        assert [u["id"] for u in res["units"]] == [u["id"] for u in units]
        by_id = {i: t for i, _, t in UNITS}
        for u in res["units"]:
            v = validate_unit(by_id[u["id"]], u["text"], src, "pt-BR", None)
            assert not v.retry, (u["id"], v.codes)
    assert runtime.ready_payload["load_s"] > 0
