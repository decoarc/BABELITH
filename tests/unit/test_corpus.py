from pathlib import Path

import pytest

from babelith.bench.corpus import Corpus, CorpusSample, corpus_hash, load_corpus

YAML = """
samples:
  - id: en_01
    path: D:/aulas/aula 1 明.mkv
    locale: en
    kind: en_10min
    split: eval
    reference: refs/en_01.yaml
  - id: zh_long
    path: D:/aulas/long.mkv
    locale: zh-CN
    kind: long
    split: tune
"""


def test_load_corpus_and_get(tmp_path: Path):
    p = tmp_path / "corpus.yaml"
    p.write_text(YAML, encoding="utf-8")
    c = load_corpus(p)
    assert c.get("en_01").path == Path("D:/aulas/aula 1 明.mkv")
    assert c.get("zh_long").reference is None
    with pytest.raises(KeyError):
        c.get("nope")


def test_corpus_hash_independent_of_order():
    c = Corpus(
        samples=[
            CorpusSample(
                id="a", path=Path("a"), locale="en", kind="en_10min", split="eval", reference=None
            )
        ]
    )
    assert corpus_hash(c, {"a": "1", "b": "2"}) == corpus_hash(c, {"b": "2", "a": "1"})
