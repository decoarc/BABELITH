"""Engine registry: which engines exist and how to launch them (spec §6.1, §6.4)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from babelith.domain.errors import BabelithError, ErrorCode
from babelith.engines.contracts import EngineDescriptor


class _RegistryFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    engines: dict[str, EngineDescriptor]


def load_registry(path: Path) -> dict[str, EngineDescriptor]:
    data: Any = yaml.safe_load(path.read_text("utf-8"))
    reg = _RegistryFile.model_validate(data)
    for key, desc in reg.engines.items():
        if key != desc.engine_id:
            raise BabelithError(
                ErrorCode.ENGINE_INCOMPATIBLE, f"registry: chave {key!r} ≠ engine_id"
            )
        if desc.kind == "runtime" and not (desc.runtime and desc.entry):
            raise BabelithError(ErrorCode.ENGINE_INCOMPATIBLE, f"registry: {key} sem runtime/entry")
    return reg.engines


def require_engine(registry: dict[str, EngineDescriptor], engine_id: str) -> EngineDescriptor:
    desc = registry.get(engine_id)
    if desc is None or desc.status == "blocked":
        raise BabelithError(
            ErrorCode.MODEL_NOT_INSTALLED,
            f"engine {engine_id!r} não registrada/instalada",
            {"engine_id": engine_id},
        )
    return desc
