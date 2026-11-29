"""Versioned glossaries (editable data, never prompts)."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from babelith.util.hashing import config_hash


class GlossaryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str
    source_locale: str
    preferred: str
    notes: str | None = None


class Glossary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    version: int
    locale: str
    entries: list[GlossaryEntry]

    @property
    def content_hash(self) -> str:
        return config_hash(self.model_dump(mode="json"))


def load_glossary(path: Path) -> Glossary:
    with path.open(encoding="utf-8") as f:
        return Glossary.model_validate(yaml.safe_load(f))
