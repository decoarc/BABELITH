from pathlib import Path

from babelith.glossary import Glossary, GlossaryEntry, load_glossary

REPO = Path(__file__).resolve().parents[2]


def test_load_example_glossary():
    g = load_glossary(REPO / "config" / "glossaries" / "digital-painting-en-zh-ptbr.yaml")
    assert g.id == "digital-painting-en-zh-ptbr" and g.version == 1 and g.locale == "pt-BR"
    assert g.entries[2] == GlossaryEntry(
        source="明暗交界线", source_locale="zh-CN", preferred="limite entre luz e sombra"
    )


def test_content_hash_changes_with_entries():
    e = GlossaryEntry(source="a", source_locale="en", preferred="b")
    g1 = Glossary(id="g", version=1, locale="pt-BR", entries=[e])
    g2 = Glossary(id="g", version=1, locale="pt-BR", entries=[e, e])
    assert len(g1.content_hash) == 64 and g1.content_hash != g2.content_hash
    assert g1.content_hash == Glossary(id="g", version=1, locale="pt-BR", entries=[e]).content_hash
