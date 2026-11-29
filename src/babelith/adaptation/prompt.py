"""Versioned adaptation prompt and strict response parsing."""

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, cast

PROMPT_VERSION = "adaptation_v1"
PROMPT_PATH = Path(__file__).resolve().parents[3] / "config" / "prompts" / f"{PROMPT_VERSION}.md"


class StructureError(ValueError):
    pass


@dataclass(frozen=True)
class AdaptationItem:
    id: str
    source_text: str
    translated_text: str
    target_syllables: int
    glossary_terms: list[str] = field(default_factory=lambda: [])


def system_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def build_adaptation_messages(items: Sequence[AdaptationItem]) -> list[dict[str, str]]:
    payload = json.dumps({"items": [asdict(i) for i in items]}, ensure_ascii=False, indent=1)
    return [
        {"role": "system", "content": system_prompt()},
        {"role": "user", "content": f"<<<DATA\n{payload}\nDATA>>>"},
    ]


def _strip_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()


def parse_adaptation_response(text: str, expected_ids: Sequence[str]) -> dict[str, str]:
    try:
        data: object = json.loads(_strip_fence(text))
    except json.JSONDecodeError as e:
        raise StructureError(f"resposta não é JSON: {e}") from e
    if not isinstance(data, dict) or not isinstance(cast(dict[str, Any], data).get("items"), list):
        raise StructureError("esperado objeto com lista 'items'")
    out: dict[str, str] = {}
    for raw in cast(list[Any], cast(dict[str, Any], data)["items"]):
        if not isinstance(raw, dict):
            raise StructureError("item não é objeto")
        item = cast(dict[str, Any], raw)
        iid, dub = item.get("id"), item.get("dub_text")
        if not isinstance(iid, str) or not isinstance(dub, str) or not dub.strip():
            raise StructureError(f"item inválido: {item!r}")
        if iid in out:
            raise StructureError(f"id duplicado: {iid}")
        out[iid] = dub.strip()
    expected = set(expected_ids)
    if set(out) != expected:
        missing, extra = sorted(expected - set(out)), sorted(set(out) - expected)
        raise StructureError(f"ids divergentes: faltando {missing}, extras {extra}")
    return out
