import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from babelith.adaptation.speech import count_syllables_pt
from babelith.dub.adapt_validate import validate_adaptation

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def fake_cls() -> Any:
    path = REPO / "runtimes" / "fake" / "fake_adapt.py"
    spec = importlib.util.spec_from_file_location("fake_adapt_mod", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["fake_adapt_mod"] = mod
    spec.loader.exec_module(mod)
    return mod.FakeAdapt


TR = "Então, bom, use um pincel de 30 pixels e não feche a camada de lineart agora, né."


def _req(tmp: Path, ids: list[str], attempt: int = 0, target: int = 12) -> dict[str, Any]:
    return {
        "schema_version": 1, "kind": "adapt", "target_locale": "pt-BR", "attempt": attempt,
        "params": {}, "output_path": str(tmp / f"out{attempt}.json"),
        "units": [{"id": i, "source_text": "src", "translated_text": TR, "target_syllables": target,
                   "glossary_terms": ["lineart"]} for i in ids],
    }  # fmt: skip


def _run(fake_cls: Any, tmp: Path, behavior: dict[str, Any], **kw: Any) -> dict[str, Any]:
    f = fake_cls()
    f.load({"behavior": behavior})
    f.handle(_req(tmp, **kw), lambda *_: None)
    return json.loads(Path(_req(tmp, **kw)["output_path"]).read_text("utf-8"))


def test_default_output_passes_validation(fake_cls: Any, tmp_path: Path) -> None:
    out = _run(fake_cls, tmp_path, {}, ids=["u1", "u2"])
    assert [u["id"] for u in out["units"]] == ["u1", "u2"] and out["calls"] == 1
    dub = out["units"][0]["dub_text"]
    assert count_syllables_pt(dub) <= 12
    v = validate_adaptation(TR, dub, ["lineart"], 60_000, 5.5, known_terms=["lineart"])
    assert v.ok, v.reasons
    assert out["structure_error"] is None and len(out["prompt_hash"]) == 64


@pytest.mark.parametrize(
    ("key", "reason"),
    [("drop_number_on", "NUMBERS"), ("drop_negation_on", "NEGATION"), ("empty_on", "EMPTY")],
)
def test_injections_fail_validation(fake_cls: Any, tmp_path: Path, key: str, reason: str) -> None:
    out = _run(fake_cls, tmp_path, {key: ["u1"]}, ids=["u1"])
    v = validate_adaptation(TR, out["units"][0]["dub_text"], ["lineart"], 60_000, 5.5)
    assert reason in v.reasons


def test_shift_and_bad_json_and_fail_attempts(fake_cls: Any, tmp_path: Path) -> None:
    out = _run(fake_cls, tmp_path, {"shift_ids_on": ["u1"]}, ids=["u1", "u2"])
    assert "u1" not in [u["id"] for u in out["units"]]
    out = _run(fake_cls, tmp_path, {"bad_json_on": ["u2"]}, ids=["u1", "u2"])
    assert out["units"] == [] and out["structure_error"]
    out = _run(fake_cls, tmp_path, {"drop_number_on": ["u1"], "fail_attempts": 1}, ids=["u1"],
               attempt=1)  # fmt: skip
    assert "30" in out["units"][0]["dub_text"]
