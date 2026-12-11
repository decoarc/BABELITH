import io
import sys

import pytest
from typer.testing import CliRunner

from babelith.cli import app


def test_version_prints_package_version():
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == "0.1.0"


def test_cli_output_is_utf8_on_a_legacy_code_page(monkeypatch: pytest.MonkeyPatch) -> None:
    from babelith.cli.common import ensure_utf8_output

    raw = io.BytesIO()
    legacy = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", legacy)
    ensure_utf8_output()
    print("aula 明 ação")
    legacy.flush()
    assert raw.getvalue().decode("utf-8").strip() == "aula 明 ação"
