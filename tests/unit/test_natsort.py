import unicodedata

from babelith.util.natsort import natural_key


def test_natural_order() -> None:
    names = ["aula 10.mp4", "Aula 2.mp4", "Introdução.mp4", "02 b.mp4", "02 a.mp4"]
    assert sorted(names, key=natural_key) == [
        "02 a.mp4", "02 b.mp4", "Aula 2.mp4", "aula 10.mp4", "Introdução.mp4",
    ]  # fmt: skip


def test_nfc_and_nfd_compare_equal() -> None:
    nfc = unicodedata.normalize("NFC", "Ação 3")
    nfd = unicodedata.normalize("NFD", "Ação 3")
    assert nfc != nfd
    assert natural_key(nfc)[:-1] == natural_key(nfd)[:-1]
    assert sorted([nfd, "Ação 10", nfc], key=natural_key)[-1] == "Ação 10"


def test_total_order_breaks_case_ties_deterministically() -> None:
    assert sorted(["a.mp4", "A.mp4"], key=natural_key) == sorted(
        ["A.mp4", "a.mp4"], key=natural_key
    )
