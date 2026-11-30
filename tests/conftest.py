import shutil

import pytest

pytest_plugins = ["fixtures.media", "fixtures.db", "fixtures.fake_rt"]


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if ffmpeg_available():
        return
    skip = pytest.mark.skip(reason="ffmpeg/ffprobe não encontrados no PATH")
    for item in items:
        if "ffmpeg" in item.keywords:
            item.add_marker(skip)
