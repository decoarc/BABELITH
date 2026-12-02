"""Versioned adaptation prompt and strict response parsing."""

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, cast

PROMPT_VERSION = "adaptation_v1"  # M0 scripts
ADAPT_PROMPT_V2 = "adaptation_v2"  # M4 (ADR 0006)
PROMPTS_DIR = Path(__file__).resolve().parents[3] / "config" / "prompts"
PROMPT_PATH = PROMPTS_DIR / f"{PROMPT_VERSION}.md"
_V1_FIELDS = ("id", "source_text", "translated_text", "target_syllables", "glossary_terms")
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


class StructureError(ValueError):
    pass


@dataclass(frozen=True)
class AdaptationItem:
    id: str
    source_text: str
    translated_text: str
    target_syllables: int
    glossary_terms: list[str] = field(default_factory=lambda: [])
    context_before: list[str] = field(default_factory=lambda: [])
    context_after: list[str] = field(default_factory=lambda: [])
    reasons: list[str] = field(default_factory=lambda: [])


def _check_version(version: str) -> Path:
    if not version.replace("_", "").isalnum():
        raise ValueError(f"versão de prompt inválida: {version!r}")
    return PROMPTS_DIR / f"{version}.md"


def system_prompt(version: str = PROMPT_VERSION) -> str:
    return _check_version(version).read_text(encoding="utf-8")


def prompt_hash(version: str) -> str:
    """SHA-256 of the system prompt file (fingerprint input, spec §5.5.1)."""
    return hashlib.sha256(_check_version(version).read_bytes()).hexdigest()


def build_adaptation_messages(
    items: Sequence[AdaptationItem], version: str = PROMPT_VERSION
) -> list[dict[str, str]]:
    rows: list[dict[str, Any]] = [asdict(i) for i in items]
    if version == PROMPT_VERSION:
        rows = [{k: r[k] for k in _V1_FIELDS} for r in rows]
    payload = json.dumps({"items": rows}, ensure_ascii=False, indent=1)
    return [
        {"role": "system", "content": system_prompt(version)},
        {"role": "user", "content": f"<<<DATA\n{payload}\nDATA>>>"},
    ]


def parse_adaptation_items(text: str) -> list[tuple[str, str]]:
    """Lenient parse: every ``(id, dub_text)`` pair in answer order. Only a non-JSON answer or
    a wrong shape is a StructureError; the core decides on missing/extra/duplicated ids."""
    try:
        data: object = json.loads(_strip_fence(_THINK.sub("", text)))
    except json.JSONDecodeError as e:
        raise StructureError(f"resposta não é JSON: {e.msg}") from e
    if not isinstance(data, dict) or not isinstance(cast(dict[str, Any], data).get("items"), list):
        raise StructureError("esperado objeto com lista 'items'")
    out: list[tuple[str, str]] = []
    for raw in cast(list[Any], cast(dict[str, Any], data)["items"]):
        if not isinstance(raw, dict):
            raise StructureError("item não é objeto")
        item = cast(dict[str, Any], raw)
        iid, dub = item.get("id"), item.get("dub_text")
        if isinstance(iid, str) and isinstance(dub, str):
            out.append((iid, dub.strip()))
    return out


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
