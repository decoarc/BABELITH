"""Fake persistent speech-adaptation engine for worker tests (ADR 0006).

Launcher ``core``: runs on the core interpreter, so it reuses the core's PT-BR syllable counter
and prompt hash. Deterministic and valid by default: drops filler words, then drops plain words
from the end until the text fits ``target_syllables``; the first word, numbers, negations and
glossary terms are never dropped. Per-unit injections, lists of unit ids:

- ``drop_number_on``: digits removed;  ``drop_negation_on``: negations removed;
- ``empty_on``: empty text;  ``shift_ids_on``: answered under another id;
- ``bad_json_on``: the whole batch answers with a structure error;
- ``truncated_on``: the whole batch is cut by the answer cap (``structure_error: TRUNCATED``).

``fail_attempts: n`` limits the injections to attempts ``0..n-1`` (default: every attempt).
The process-level behaviours of ``FakeASR`` (crash_on, delay_ms, fail_load, ...) apply too.
"""

from __future__ import annotations

import signal
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
import rt_protocol  # noqa: E402
from fake_engine import FakeASR  # noqa: E402

from babelith.adaptation.prompt import ADAPT_PROMPT_V2, prompt_hash  # noqa: E402
from babelith.adaptation.speech import count_syllables_pt  # noqa: E402

FILLERS = frozenset({"então", "né", "ok", "bom", "assim", "tipo"})
NEGATIONS = frozenset({"não", "nunca", "nem", "sem", "nenhum", "nenhuma", "jamais", "ninguém",
                       "nada"})  # fmt: skip
_PUNCT = ",.;:!?…"


def _core(word: str) -> str:
    return word.strip(_PUNCT).lower()


class FakeAdapt(FakeASR):
    calls = 0

    def _dispatch(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("kind") != "adapt":
            raise rt_protocol.EngineFailure("INVALID_INPUT", "fake_adapt só adapta")
        self.calls += 1
        attempt = int(payload.get("attempt", 0))
        limit = self.behavior.get("fail_attempts")
        inject = limit is None or attempt < int(limit)
        units: list[dict[str, Any]] = []
        error: str | None = None
        ids = [u["id"] for u in payload["units"]]
        if any(self._hit("truncated_on", i, inject) for i in ids):
            error = "TRUNCATED"
        elif any(self._hit("bad_json_on", i, inject) for i in ids):
            error = "resposta não é JSON (simulada)"
        else:
            for u in payload["units"]:
                uid = str(u["id"])
                out_id = f"{uid}_deslocado" if self._hit("shift_ids_on", uid, inject) else uid
                units.append({"id": out_id, "dub_text": self._adapt(u, inject)})
        prompt = str(payload.get("params", {}).get("prompt") or ADAPT_PROMPT_V2)
        out = Path(payload["output_path"])
        self._write(out, {
            "schema_version": 1, "engine_id": "fake_adapt", "model_id": "fake",
            "model_revision": "0", "prompt_hash": prompt_hash(prompt), "load_s": 0.0,
            "infer_s": 0.0, "units": units, "structure_error": error, "calls": self.calls,
        })  # fmt: skip
        return {"output_path": str(out), "units": len(units)}

    def _hit(self, key: str, unit_id: str, inject: bool) -> bool:
        return inject and unit_id in (self.behavior.get(key) or [])

    def _adapt(self, u: dict[str, Any], inject: bool) -> str:
        uid = str(u["id"])
        if self._hit("empty_on", uid, inject):
            return ""
        terms = {w for t in u.get("glossary_terms") or [] for w in t.lower().split()}
        words = [w for w in str(u["translated_text"]).split() if _core(w) not in FILLERS]

        def protected(w: str) -> bool:
            c = _core(w)
            return any(ch.isdigit() for ch in c) or c in NEGATIONS or c in terms

        target = int(u["target_syllables"])
        while count_syllables_pt(" ".join(words)) > target:
            drop = next((i for i in range(len(words) - 1, 0, -1) if not protected(words[i])), None)
            if drop is None or len(words) <= 1:
                break
            del words[drop]
        if self._hit("drop_number_on", uid, inject):
            words = [w for w in words if not any(ch.isdigit() for ch in w)]
        if self._hit("drop_negation_on", uid, inject):
            words = [w for w in words if _core(w) not in NEGATIONS]
        text = " ".join(w.strip(",;:") for w in words).strip(_PUNCT + " ")
        return f"{text[:1].upper()}{text[1:]}." if text else ""


if __name__ == "__main__":
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, signal.SIG_DFL)
    raise SystemExit(rt_protocol.serve(FakeAdapt()))
