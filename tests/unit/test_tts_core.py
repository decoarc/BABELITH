import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "runtimes" / "_common"))


@pytest.fixture
def core() -> Any:
    spec = importlib.util.spec_from_file_location("tts_core", REPO / "runtimes/_common/tts_core.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["tts_core"] = mod
    spec.loader.exec_module(mod)
    return mod


class FakeBackend:
    def __init__(self, duration: bool = True, fail: BaseException | None = None) -> None:
        self.supports_duration_control = duration
        self.fail = fail
        self.calls: list[dict[str, Any]] = []
        self.prompts: list[str] = []
        self.freed = 0

    def clone_prompt(self, wav: str, text: str) -> str:
        self.prompts.append(wav)
        return f"prompt:{wav}"

    def synthesize(
        self, text: str, prompt: Any, target_ms: int | None, seed: int, path: Path
    ) -> int:
        if self.fail is not None:
            raise self.fail
        self.calls.append({"text": text, "prompt": prompt, "target_ms": target_ms, "seed": seed})
        path.write_bytes(b"RIFF")
        return 24_000

    def configure(self, params: dict[str, Any]) -> None:
        self.params = params

    def is_oom(self, e: BaseException) -> bool:
        return "out of memory" in str(e)

    def free(self) -> None:
        self.freed += 1


def _req(tmp: Path, items: list[dict[str, Any]], voice: dict[str, Any] | None = None,
         seed: int = 10) -> dict[str, Any]:  # fmt: skip
    return {
        "schema_version": 1, "kind": "tts", "locale": "pt-BR", "items": items, "seed": seed,
        "attempt": 0, "params": {}, "out_dir": str(tmp / "takes"),
        "output_path": str(tmp / "out.json"),
        "voice": voice or {"id": "v", "reference_wav": "ref.wav", "reference_text": "t",
                           "reference_sha256": "a" * 64},
    }  # fmt: skip


META = {"engine_id": "omnivoice", "model_id": "m", "model_revision": "r", "load_s": 1.0}


def test_items_in_order_with_seed_per_item_and_target(core: Any, tmp_path: Path) -> None:
    b = FakeBackend()
    eng = core.TTSCore(b, META)
    items = [{"id": "u2", "text": "b"}, {"id": "u1", "text": "a", "target_ms": 900}]
    eng.handle(_req(tmp_path, items), lambda *_: None)
    out = json.loads((tmp_path / "out.json").read_text("utf-8"))
    assert [i["id"] for i in out["items"]] == ["u2", "u1"] and out["synthesized"] == 2
    assert [c["seed"] for c in b.calls] == [10, 11]
    assert [c["target_ms"] for c in b.calls] == [None, 900]
    assert out["supports_duration_control"] is True and out["warnings"] == []
    assert out["engine_id"] == "omnivoice" and out["load_s"] == 1.0
    assert all(Path(i["wav_path"]).parent == tmp_path / "takes" for i in out["items"])


def test_clone_prompt_built_once_per_reference(core: Any, tmp_path: Path) -> None:
    b = FakeBackend()
    eng = core.TTSCore(b, META)
    for _ in range(2):
        eng.handle(_req(tmp_path, [{"id": "u1", "text": "a"}]), lambda *_: None)
    assert b.prompts == ["ref.wav"] and b.calls[0]["prompt"] == "prompt:ref.wav"
    none = {"id": "none", "reference_wav": None, "reference_text": None, "reference_sha256": None}
    eng.handle(_req(tmp_path, [{"id": "u1", "text": "a"}], voice=none), lambda *_: None)
    assert b.calls[-1]["prompt"] is None


def test_target_ignored_with_warning_without_duration_control(core: Any, tmp_path: Path) -> None:
    b = FakeBackend(duration=False)
    core.TTSCore(b, META).handle(_req(tmp_path, [{"id": "u1", "text": "a", "target_ms": 500}]),
                                 lambda *_: None)  # fmt: skip
    out = json.loads((tmp_path / "out.json").read_text("utf-8"))
    assert b.calls[0]["target_ms"] is None and out["supports_duration_control"] is False
    assert any("target_ms" in w for w in out["warnings"])


@pytest.mark.parametrize("items", [
    [], [{"id": "u1", "text": ""}], [{"id": "u1", "text": "a"}, {"id": "u1", "text": "b"}],
    [{"id": "../x", "text": "a"}],
])  # fmt: skip
def test_invalid_requests(core: Any, tmp_path: Path, items: list[dict[str, Any]]) -> None:
    with pytest.raises(core.rt_protocol.EngineFailure) as e:
        core.TTSCore(FakeBackend(), META).handle(_req(tmp_path, items), lambda *_: None)
    assert e.value.code == "INVALID_INPUT"


def test_oom_maps_frees_and_hides_text(core: Any, tmp_path: Path) -> None:
    b = FakeBackend(fail=RuntimeError("CUDA out of memory. texto secreto"))
    with pytest.raises(core.rt_protocol.EngineFailure) as e:
        core.TTSCore(b, META).handle(_req(tmp_path, [{"id": "u1", "text": "texto secreto"}]),
                                     lambda *_: None)  # fmt: skip
    assert e.value.code == "OOM" and b.freed == 1 and "secreto" not in e.value.message


def test_one_failing_item_is_left_out_not_the_batch(core: Any, tmp_path: Path) -> None:
    class Picky(FakeBackend):
        def synthesize(self, text: str, prompt: Any, target_ms: int | None, seed: int,
                       path: Path) -> int:  # fmt: skip
            if text == "ruim":
                raise ValueError("texto secreto")
            return super().synthesize(text, prompt, target_ms, seed, path)

    items = [{"id": "u1", "text": "a"}, {"id": "u2", "text": "ruim"}, {"id": "u3", "text": "c"}]
    core.TTSCore(Picky(), META).handle(_req(tmp_path, items), lambda *_: None)
    out = json.loads((tmp_path / "out.json").read_text("utf-8"))
    assert [i["id"] for i in out["items"]] == ["u1", "u3"] and out["synthesized"] == 2
    assert any("u2" in w and "ValueError" in w for w in out["warnings"])
    assert not any("secreto" in w for w in out["warnings"])


def test_items_are_written_atomically_under_their_file_name(core: Any, tmp_path: Path) -> None:
    b = FakeBackend()
    core.TTSCore(b, META).handle(_req(tmp_path, [{"id": "u1", "text": "a", "file": "f" * 64}]),
                                 lambda *_: None)  # fmt: skip
    out = json.loads((tmp_path / "out.json").read_text("utf-8"))
    assert Path(out["items"][0]["wav_path"]).name == "f" * 64 + ".wav"
    assert sorted(p.name for p in (tmp_path / "takes").iterdir()) == ["f" * 64 + ".wav"]
