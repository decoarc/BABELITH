from typing import cast

from babelith.translate.doc import (
    TranslationDoc,
    TranslationUnit,
    UnitStatus,
    issues_from_translation,
)


def _doc(*units: TranslationUnit) -> TranslationDoc:
    return TranslationDoc(schema_version=1, batch_ordinal=0, source_locale="en",
                          target_locale="pt-BR", glossary_hash=None,
                          engine={"engine_id": "fake_mt", "model_id": "fake"},
                          units=list(units))  # fmt: skip


def _u(
    uid: str, status: str, tr: str | None, codes: list[str], detail: str = ""
) -> TranslationUnit:
    status_ = cast(UnitStatus, status)
    return TranslationUnit(
        id=uid, start_ms=1_000, end_ms=3_000, source_text="Draw 3 secret circles.",
        translated_text=tr, attempts=3 if status == "missing" else 1, codes=codes,
        detail=detail, status=status_,
    )  # fmt: skip


def test_missing_is_blocker_issue_with_excerpt() -> None:
    doc = _doc(_u("sen_00001", "missing", None, ["WRONG_SCRIPT"]), _u("sen_00002", "ok", "x", []))
    (iss,) = issues_from_translation(doc)
    assert iss.code == "TRANSLATION_MISSING" and iss.severity == "blocker"
    assert iss.excerpt == "Draw 3 secret circles." and iss.start_ms == 1_000
    assert "WRONG_SCRIPT" in iss.message and "secret" not in iss.message


def test_warning_issue_message_has_no_translated_text() -> None:
    u = _u("sen_00003", "warning", "Desenhe três círculos secretos.", ["NUMBER_MISSING"],
           "NUMBER_MISSING: 3")  # fmt: skip
    (iss,) = issues_from_translation(_doc(u))
    assert iss.code == "TRANSLATION_CHECK" and iss.severity == "warning"
    assert "NUMBER_MISSING" in iss.message and "secret" not in iss.message
    assert "círculos" not in iss.message and iss.excerpt == "Draw 3 secret circles."
