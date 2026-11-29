import pytest

from babelith.export.verify import duration_within, parse_streamhash

H1 = "a" * 64
H2 = "b" * 64


def test_parse_streamhash_ffmpeg9_ignores_extradata():
    out = (
        f"#format: stream checksums\n#extradata 0, 46, {H1}\n#stream#, size, hash\n0, 7649, {H2}\n"
    )
    assert parse_streamhash(out) == H2


def test_parse_streamhash_legacy_format():
    assert parse_streamhash(f"0,v,SHA256={H2.upper()}\n") == H2


def test_parse_streamhash_missing():
    with pytest.raises(ValueError):
        parse_streamhash("#format: stream checksums\n")


def test_duration_within():
    assert duration_within(10_050, 10_000) and not duration_within(10_101, 10_000)
