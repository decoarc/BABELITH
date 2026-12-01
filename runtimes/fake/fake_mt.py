"""Fake persistent translation engine for worker tests (ADR 0005). Stdlib only.

Deterministic and valid by default: ``tradução <id>`` (``中文翻译 <id>`` for a CJK
target; digits of the id spelled as letters, so the id adds no numbers), then the numbers
of the source text and the ``preferred`` glossary terms whose ``source`` occurs in it.
The process-level behaviours of ``FakeASR`` (crash_on, delay_ms, fail_load, ...) apply too.
Per-unit injections, lists of unit ids:

- ``empty_on``: empty output;  ``cjk_on``: Chinese output;  ``duplicate_on``: repeated output;
- ``drop_numbers_on``: no numbers;  ``explain_on``: an explanation before the text.

``fail_attempts: n`` limits the injections to attempts ``0..n-1`` (default: every attempt).
"""

from __future__ import annotations

import re
import signal
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
import rt_protocol  # noqa: E402
from fake_engine import FakeASR  # noqa: E402

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_SPELL = str.maketrans("0123456789", "abcdefghij")


class FakeMT(FakeASR):
    _word = "tradução"

    def _dispatch(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("kind") != "translate":
            raise rt_protocol.EngineFailure("INVALID_INPUT", "fake_mt só traduz")
        attempt = int(payload.get("attempt", 0))
        limit = self.behavior.get("fail_attempts")
        inject = limit is None or attempt < int(limit)
        glossary = payload.get("glossary") or []
        cjk = str(payload.get("target_locale", "")).lower().split("-")[0] in ("zh", "ja", "ko")
        self._word = "中文翻译" if cjk else "tradução"
        units = [
            {"id": u["id"], "text": self._translate(u["id"], u["text"], glossary, inject)}
            for u in payload["units"]
        ]
        out = Path(payload["output_path"])
        self._write(out, {
            "schema_version": 1, "engine_id": "fake_mt", "model_id": "fake",
            "model_revision": "0", "prompt_template": "fake", "load_s": 0.0, "infer_s": 0.0,
            "units": units,
        })  # fmt: skip
        return {"output_path": str(out), "units": len(units)}

    def _hit(self, key: str, unit_id: str, inject: bool) -> bool:
        return inject and unit_id in (self.behavior.get(key) or [])

    def _translate(
        self, unit_id: str, text: str, glossary: list[dict[str, str]], inject: bool
    ) -> str:
        if self._hit("empty_on", unit_id, inject):
            return ""
        if self._hit("cjk_on", unit_id, inject):
            return "这是没有翻译的中文输出内容"
        parts = [f"{self._word} {unit_id.translate(_SPELL)}"]
        if not self._hit("drop_numbers_on", unit_id, inject):
            parts += _NUMBER.findall(text)
        low = text.lower()
        parts += [g["preferred"] for g in glossary if g["source"].lower() in low]
        out = " ".join(parts)
        if self._hit("duplicate_on", unit_id, inject):
            out = " ".join([out] * 8)
        if self._hit("explain_on", unit_id, inject):
            out = "Here is the translation: " + out
        return out


if __name__ == "__main__":
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, signal.SIG_DFL)
    raise SystemExit(rt_protocol.serve(FakeMT()))
