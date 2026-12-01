from babelith.asr.normalize import normalize_text


def test_zh_cn_traditional_to_simplified() -> None:
    assert normalize_text("這個明暗交界線", "zh-CN") == "这个明暗交界线"
    assert normalize_text("這個", "zh") == "这个"


def test_zh_tw_simplified_to_traditional() -> None:
    assert normalize_text("这个", "zh-TW") == "這個"


def test_en_untouched_except_spaces() -> None:
    assert (
        normalize_text("  Draw   the 3 shapes,\tthen 1.5x!  ", "en")
        == "Draw the 3 shapes, then 1.5x!"
    )


def test_unicode_nfc() -> None:
    assert normalize_text("ação", "pt-BR") == "ação"
