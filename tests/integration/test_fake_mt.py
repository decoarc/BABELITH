import json
from pathlib import Path
from typing import Any

from babelith.config.settings import ExecutionSettings
from babelith.engines.registry import load_registry
from babelith.engines.supervisor import EngineRuntime
from babelith.infrastructure.workspace import Workspace
from babelith.translate.validate import validate_unit

REPO = Path(__file__).resolve().parents[2]
FAST = ExecutionSettings(engine_heartbeat_seconds=0.2)


def _req(out: Path, attempt: int) -> dict[str, Any]:
    units = [{"id": f"sen_0000{i}", "text": t, "context_before": [], "context_after": []}
             for i, t in enumerate(["Draw 3 circles now.", "This is gesture drawing.",
                                    "Then paint the light."])]  # fmt: skip
    return {"schema_version": 1, "kind": "translate", "source_locale": "en",
            "target_locale": "pt-BR", "units": units,
            "glossary": [{"source": "gesture drawing", "preferred": "desenho gestual"}],
            "params": {}, "attempt": attempt, "output_path": str(out)}  # fmt: skip


def test_fake_mt_translates_and_injects(ws: Workspace) -> None:
    desc = load_registry(REPO / "config" / "engines.yaml")["fake_mt"]
    behavior = {"empty_on": ["sen_00001"], "fail_attempts": 1}
    with EngineRuntime.start(desc, ws, FAST, "wks_t", {"behavior": behavior},
                             gpu_query=lambda: None) as rt:  # fmt: skip
        first, second = ws.tmp_dir / "a.json", ws.tmp_dir / "b.json"
        rt.request(_req(first, 0))
        rt.request(_req(second, 1))
    r0 = json.loads(first.read_text("utf-8"))
    r1 = json.loads(second.read_text("utf-8"))
    assert r0["engine_id"] == "fake_mt" and [u["id"] for u in r0["units"]] == [
        "sen_00000", "sen_00001", "sen_00002"
    ]  # fmt: skip
    t0 = {u["id"]: u["text"] for u in r0["units"]}
    t1 = {u["id"]: u["text"] for u in r1["units"]}
    assert t0["sen_00001"] == "" and "desenho gestual" in t1["sen_00001"]
    assert t0["sen_00000"].startswith("tradução sen_") and " 3" in t0["sen_00000"]
    src = {"sen_00000": "Draw 3 circles now.", "sen_00002": "Then paint the light."}
    for uid, s in src.items():
        assert validate_unit(s, t1[uid], "en", "pt-BR", None).codes == []
