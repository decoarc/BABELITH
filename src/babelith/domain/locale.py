"""BCP-47 tag normalization (language[-Script][-REGION])."""

import re

from babelith.domain.errors import BabelithError, ErrorCode

_LANG = re.compile(r"^[a-z]{2,3}$")
_SCRIPT = re.compile(r"^[a-z]{4}$")
_REGION = re.compile(r"^(?:[a-z]{2}|\d{3})$")


def _invalid(tag: str) -> BabelithError:
    msg = f"idioma inválido: {tag!r} (use BCP-47, ex.: pt-BR)"
    return BabelithError(ErrorCode.INVALID_INPUT, msg)


def normalize_locale(tag: str, allow_auto: bool = False) -> str:
    raw = tag.strip().replace("_", "-").lower()
    if raw == "auto":
        if allow_auto:
            return "auto"
        raise BabelithError(ErrorCode.INVALID_INPUT, "'auto' só é aceito como idioma de origem")
    parts = raw.split("-")
    if not parts or not _LANG.match(parts[0]) or len(parts) > 3:
        raise BabelithError(
            ErrorCode.INVALID_INPUT, f"idioma inválido: {tag!r} (use BCP-47, ex.: pt-BR)"
        )
    out = [parts[0]]
    rest = parts[1:]
    if rest and _SCRIPT.match(rest[0]):
        out.append(rest.pop(0).title())
    if rest and _REGION.match(rest[0]):
        out.append(rest.pop(0).upper())
    if rest:
        raise BabelithError(
            ErrorCode.INVALID_INPUT, f"idioma inválido: {tag!r} (use BCP-47, ex.: pt-BR)"
        )
    return "-".join(out)
