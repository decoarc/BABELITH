"""Benchmark corpus manifest."""

from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from babelith.util.canonical import canonical_json
from babelith.util.hashing import sha256_hex


class CorpusSample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    path: Path
    locale: str
    kind: Literal["en_10min", "zh_10min", "hard_10min", "long"]
    split: Literal["tune", "eval"]
    reference: Path | None = None


class Corpus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    samples: list[CorpusSample]

    def get(self, sample_id: str) -> CorpusSample:
        for s in self.samples:
            if s.id == sample_id:
                return s
        raise KeyError(sample_id)


def load_corpus(path: Path) -> Corpus:
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return Corpus.model_validate(data)


def corpus_hash(corpus: Corpus, hashes: Mapping[str, str]) -> str:
    """Hash of the sorted (sample_id, file_sha256) pairs; `corpus` kept for interface parity."""
    del corpus
    return sha256_hex(canonical_json(sorted(hashes.items())))
