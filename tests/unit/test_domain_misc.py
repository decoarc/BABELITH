import re

import pytest

from babelith.domain.errors import BabelithError, ErrorCode, is_retryable
from babelith.domain.ids import new_id, utcnow_iso
from babelith.domain.locale import normalize_locale


def test_retryable_codes() -> None:
    assert {c for c in ErrorCode if is_retryable(c)} == {
        ErrorCode.TIMEOUT,
        ErrorCode.OOM,
        ErrorCode.UNKNOWN,
    }


def test_error_carries_code_and_details() -> None:
    e = BabelithError(ErrorCode.DISK_FULL, "sem espaço", {"free_mb": 10})
    assert e.code is ErrorCode.DISK_FULL and e.details == {"free_mb": 10} and "sem espaço" in str(e)


@pytest.mark.parametrize(
    "raw,norm",
    [("pt-br", "pt-BR"), ("PT_BR", "pt-BR"), ("zh-cn", "zh-CN"), ("EN", "en"),
     ("zh-hant-tw", "zh-Hant-TW"), ("es-419", "es-419")],
)  # fmt: skip
def test_normalize_locale(raw: str, norm: str) -> None:
    assert normalize_locale(raw) == norm


def test_auto_only_when_allowed() -> None:
    assert normalize_locale("AUTO", allow_auto=True) == "auto"
    with pytest.raises(BabelithError) as e:
        normalize_locale("auto")
    assert e.value.code is ErrorCode.INVALID_INPUT
    for bad in ("português", "", "p", "pt-BRAZIL-x-y-z-w"):
        with pytest.raises(BabelithError):
            normalize_locale(bad)


def test_ids_and_timestamps() -> None:
    assert re.fullmatch(r"job_[0-9a-f]{32}", new_id("job"))
    assert new_id("job") != new_id("job")
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", utcnow_iso())
