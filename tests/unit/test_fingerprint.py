from babelith.application.fingerprint import task_fingerprint
from babelith.engines.contracts import EngineDescriptor

DESC = EngineDescriptor(
    engine_id="fake_asr", engine_version="1", model_id="fake", model_revision="0",
    kind="runtime", stage="asr", runtime="fake", entry="fake_engine.py",
)  # fmt: skip


def test_fingerprint_is_stable_and_order_independent() -> None:
    a = task_fingerprint("asr", DESC, {"audio_16k": "aa", "x": "bb"}, {"beam": 5, "vad": True})
    b = task_fingerprint("asr", DESC, {"x": "bb", "audio_16k": "aa"}, {"vad": True, "beam": 5})
    assert a == b and len(a) == 64


def test_fingerprint_changes_with_semantics() -> None:
    base = task_fingerprint("asr", DESC, {"audio_16k": "aa"}, {"beam": 5})
    assert base != task_fingerprint("asr", DESC, {"audio_16k": "ab"}, {"beam": 5})
    assert base != task_fingerprint("asr", DESC, {"audio_16k": "aa"}, {"beam": 4})
    assert base != task_fingerprint(
        "asr", DESC.model_copy(update={"model_revision": "1"}), {"audio_16k": "aa"}, {"beam": 5}
    )
    assert base != task_fingerprint("other", DESC, {"audio_16k": "aa"}, {"beam": 5})
    assert base != task_fingerprint("asr", DESC, {"audio_16k": "aa"}, {"beam": 5}, schema=2)
    # campos operacionais não entram (status/licença não mudam a saída)
    assert base == task_fingerprint(
        "asr", DESC.model_copy(update={"status": "validated"}), {"audio_16k": "aa"}, {"beam": 5}
    )


def test_model_override_changes_fingerprint() -> None:
    base = task_fingerprint("asr", DESC, {"a": "1"}, {})
    assert task_fingerprint("asr", DESC, {"a": "1"}, {}, model=("fake", "0")) == base
    other = task_fingerprint("asr", DESC, {"a": "1"}, {}, model=("large-v3", "edaa"))
    assert other != base
    assert other != task_fingerprint("asr", DESC, {"a": "1"}, {}, model=("large-v3", "ffff"))
