"""Engine registry: which engines exist and how to launch them (spec §6.1, §6.4)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict

from babelith.domain.errors import BabelithError, ErrorCode
from babelith.engines.contracts import EngineDescriptor, ModelSpec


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


def require_model(
    desc: EngineDescriptor, model_id: str, models_root: Path | None
) -> tuple[ModelSpec, Path | None]:
    """The registered model and its local directory; MODEL_NOT_INSTALLED if absent.

    A model with ``dir == ""`` needs no weights (fake engines) and resolves to ``None``.
    """
    spec = desc.models.get(model_id)
    if spec is None:
        raise BabelithError(
            ErrorCode.MODEL_NOT_INSTALLED,
            f"modelo {model_id!r} não registrado para a engine {desc.engine_id!r}",
            {"engine_id": desc.engine_id, "model_id": model_id},
        )
    if spec.dir == "":
        return spec, None
    path = models_root / spec.dir if models_root is not None else None
    if path is None or not (path / "model.bin").is_file():
        raise BabelithError(
            ErrorCode.MODEL_NOT_INSTALLED,
            f"pesos do modelo {model_id!r} ausentes em models/{spec.dir}: "
            "provisione o modelo (nenhum download é automático)",
            {"engine_id": desc.engine_id, "model_id": model_id},
        )
    return spec, path
