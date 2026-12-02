import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from babelith.audio.qa import analyze_wav

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def fake_cls() -> Any:
    path = REPO / "runtimes" / "fake" / "fake_tts.py"
    spec = importlib.util.spec_from_file_location("fake_tts_mod", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["fake_tts_mod"] = mod
    spec.loader.exec_module(mod)
    return mod


def _req(tmp: Path, items: list[dict[str, Any]], attempt: int = 0) -> dict[str, Any]:
    return {
        "schema_version": 1, "kind": "tts", "locale": "pt-BR", "items": items, "seed": 1,
        "attempt": attempt, "params": {}, "out_dir": str(tmp / f"takes{attempt}"),
        "output_path": str(tmp / f"out{attempt}.json"),
        "voice": {"id": "none", "reference_wav": None, "reference_text": None,
                  "reference_sha256": None},
    }  # fmt: skip


def _run(mod: Any, tmp: Path, behavior: dict[str, Any], items: list[dict[str, Any]],
         attempt: int = 0) -> dict[str, Any]:  # fmt: skip
    f = mod.FakeTTS()
    f.load({"behavior": behavior})
    req = _req(tmp, items, attempt)
    f.handle(req, lambda *_: None)
    return json.loads(Path(req["output_path"]).read_text("utf-8"))


def test_duration_follows_syllables_or_target(fake_cls: Any, tmp_path: Path) -> None:
    items = [{"id": "u1", "text": "casa casa casa"}, {"id": "u2", "text": "casa", "target_ms": 900}]
    out = _run(fake_cls, tmp_path, {}, items)
    assert out["synthesized"] == 2 and out["supports_duration_control"] is True
    s1, s2 = (analyze_wav(Path(i["wav_path"])) for i in out["items"])
    assert abs(s1.duration_ms - 1000) <= 5  # 6 syllables / 6 sps
    assert abs(s2.duration_ms - 900) <= 5 and s1.sample_rate == 24_000
    assert s1.clipped_ratio == 0 and s1.silence_ratio < 0.1


def test_injections(fake_cls: Any, tmp_path: Path) -> None:
    items = [{"id": "e", "text": "casa"}, {"id": "c", "text": "casa"}, {"id": "s", "text": "casa"}]
    out = _run(fake_cls, tmp_path, {"empty_on": ["e"], "clip_on": ["c"], "silent_on": ["s"]}, items)
    e, c, s = (analyze_wav(Path(i["wav_path"])) for i in out["items"])
    assert e.duration_ms == 0 and c.clipped_ratio > 0 and s.silence_ratio > 0.9
    out = _run(fake_cls, tmp_path, {"empty_on": ["e"], "fail_attempts": 1}, items[:1], attempt=1)
    assert analyze_wav(Path(out["items"][0]["wav_path"])).duration_ms > 0


def test_rate_behaviour_slows_the_voice(fake_cls: Any, tmp_path: Path) -> None:
    out = _run(fake_cls, tmp_path, {"rate_sps": 3.0}, [{"id": "u1", "text": "casa casa casa"}])
    assert abs(analyze_wav(Path(out["items"][0]["wav_path"])).duration_ms - 2000) <= 5
