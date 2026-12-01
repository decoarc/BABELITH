from pathlib import Path

from babelith.glossary import Glossary, load_glossary
from babelith.translate.validate import validate_batch_ids, validate_unit

REPO = Path(__file__).resolve().parents[2]


def _g() -> Glossary:
    return load_glossary(REPO / "config" / "glossaries" / "digital-painting-en-zh-ptbr.yaml")


def _v(src: str, tr: str | None, sl: str = "en", tl: str = "pt-BR", g: Glossary | None = None):
    return validate_unit(src, tr, sl, tl, g)


def test_valid_translation_ok() -> None:
    v = _v("Now draw the 3 big shapes.", "Agora desenhe as 3 formas grandes.")
    assert v.ok and not v.retry and v.codes == []
    v = _v("先画3个大形。", "Primeiro desenhe 3 formas grandes.", sl="zh-CN")
    assert v.ok and v.codes == []


def test_empty_is_retry() -> None:
    for tr in (None, "", "   \n"):
        v = _v("Hello there my friend.", tr)
        assert not v.ok and v.retry and v.codes == ["EMPTY"]


def test_wrong_script_is_retry() -> None:
    v = _v("先画大形然后再画细节。", "先画大形然后再画细节。", sl="zh-CN")
    assert not v.ok and v.retry and "WRONG_SCRIPT" in v.codes
    assert _v("线稿 is lineart.", "线稿 é lineart (desenho de linhas).").ok  # 2 CJK of many letters


def test_length_ratio_is_retry() -> None:
    src = "Paint the light first."
    v = _v(src, "Pinte a luz primeiro. " * 6)
    assert not v.ok and v.retry and "LENGTH_RATIO" in v.codes
    assert "LENGTH_RATIO" in _v("This is a long sentence about painting light.", "Luz.").codes
    zh = "先画亮部。"
    assert _v(zh, "Pinte primeiro as áreas de luz.", sl="zh-CN").ok  # ratio vs CJK characters
    assert _v("好", "Está bem.", sl="zh-CN").ok  # short sources are not penalized


def test_explanation_is_retry() -> None:
    for tr in ("Here is the translation: Pinte a luz.", "Tradução: Pinte a luz.",
               "Pinte a luz.\nNota: traduzi de forma literal."):  # fmt: skip
        v = _v("Paint the light.", tr)
        assert not v.ok and v.retry and v.codes == ["EXPLANATION"], tr


def test_numbers_written_out_are_warning_not_retry() -> None:
    v = _v("Draw 3 circles.", "Desenhe três círculos.")
    assert v.ok and not v.retry and v.codes == ["NUMBER_MISSING"] and "3" in v.detail
    v = _v("Draw circles.", "Desenhe 3 círculos.")
    assert v.ok and v.codes == ["NUMBER_ADDED"]


def test_glossary_missing_is_warning() -> None:
    v = _v("This is gesture drawing.", "Isto é desenho de gesto.", g=_g())
    assert v.ok and not v.retry and v.codes == ["GLOSSARY_MISSING"]
    assert "desenho gestual" in v.detail
    assert _v("This is gesture drawing.", "Isto é desenho gestual.", g=_g()).codes == []


def test_detail_never_carries_text() -> None:
    v = _v("Paint the secret light now.", "Pinte a luz secreta agora. " * 8)
    assert "secret" not in v.detail and "secreta" not in v.detail


def test_ids_mismatch_reports_missing_extra_duplicate() -> None:
    assert validate_batch_ids(["a", "b"], ["a", "b"]) == []
    assert validate_batch_ids(["a", "b", "c"], ["a", "a", "x"]) == [
        "missing:b", "missing:c", "extra:x", "duplicate:a"
    ]  # fmt: skip


# ---------------------------------------------------------------- final-review fixes
def test_echo_of_source_is_retry() -> None:
    src = "We use the brush to paint the light side."
    v = _v(src, src)
    assert not v.ok and v.retry and "UNTRANSLATED" in v.codes
    v = _v(src, "We use the brush, to paint the LIGHT side!", tl="zh-CN")
    assert not v.ok and v.retry and "UNTRANSLATED" in v.codes
    v = _v(src, "We use the brush to paint the light side area here.", tl="zh-CN")
    assert v.retry and "WRONG_SCRIPT" in v.codes  # a CJK target must contain CJK
    assert _v("OK", "OK").ok  # too short to call an echo
    assert _v("Photoshop", "Photoshop").ok


def test_doubled_translation_is_retry() -> None:
    pt = "Pinte primeiro a luz principal da cena."
    v = _v("Paint the main light of the scene first.", f"{pt} {pt}")
    assert not v.ok and v.retry and "DUPLICATED" in v.codes
    v = _v("先画场景的主光源。", f"{pt}{pt}", sl="zh-CN")
    assert v.retry and "DUPLICATED" in v.codes
    ok = _v("Okay, okay, okay.", "Tudo bem, tudo bem, tudo bem.")
    assert ok.ok  # the source repeats as much as the output


def test_legitimate_sentences_are_not_explanations() -> None:
    assert _v("这是图层面板。", "Here's the layers panel.", sl="zh-CN", tl="en").ok
    assert _v("Translating this term is hard.", "A tradução deste termo é complicada.").ok
    assert _v("Translation matters.", "翻译很重要。", tl="zh-CN").ok
    assert _v("Paint the light.", "翻译：Pinte a luz.").codes == ["EXPLANATION"]
