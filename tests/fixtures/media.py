"""Media fixtures generated with FFmpeg (session-scoped, skipped when FFmpeg is missing)."""

import shutil
import subprocess
from pathlib import Path

import pytest


def _ffmpeg(*args: str) -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg não encontrado no PATH")
    subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n", *args],
        check=True,
        stdin=subprocess.DEVNULL,
    )


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("media")


@pytest.fixture(scope="session")
def sine_wav(media_dir: Path) -> Path:
    out = media_dir / "sine 440.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=3:sample_rate=48000", str(out))
    return out


@pytest.fixture(scope="session")
def sine_wav_48k(sine_wav: Path) -> Path:
    return sine_wav


@pytest.fixture(scope="session")
def silence_wav(media_dir: Path) -> Path:
    out = media_dir / "silence.wav"
    _ffmpeg("-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", "5", str(out))
    return out


@pytest.fixture(scope="session")
def video_with_audio(media_dir: Path) -> Path:
    out = media_dir / "aula 1 — 明暗交界线 ação.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=25",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=3:sample_rate=48000",
        "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
        str(out),
    )  # fmt: skip
    return out


@pytest.fixture(scope="session")
def video_no_audio(media_dir: Path) -> Path:
    out = media_dir / "sem áudio.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc=duration=2:size=160x120:rate=25",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(out),
    )  # fmt: skip
    return out


@pytest.fixture(scope="session")
def video_delayed_audio(media_dir: Path) -> Path:
    """3 s video whose 2 s audio track starts at 1.0 s (stream start_time > format start)."""
    out = media_dir / "áudio atrasado 明.mkv"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc=duration=3:size=160x120:rate=25",
        "-itsoffset", "1.0",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2:sample_rate=48000",
        "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "flac",
        str(out),
    )  # fmt: skip
    return out


@pytest.fixture(scope="session")
def audio_9min(media_dir: Path) -> Path:
    """9 min audio-only lesson stand-in (tone, no silence): 3 forced chunks at target 180 s."""
    out = media_dir / "aula longa 明.mkv"
    _ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=330:duration=540:sample_rate=16000",
        "-c:a", "flac", str(out),
    )  # fmt: skip
    return out


@pytest.fixture(scope="session")
def audio_1min(media_dir: Path) -> Path:
    """60 s tone: the fake ASR yields 30 contiguous "fake k" segments (~5 sentence units)."""
    out = media_dir / "aula curta 明.mkv"
    _ffmpeg(
        "-f", "lavfi", "-i", "sine=frequency=330:duration=60:sample_rate=16000",
        "-c:a", "flac", str(out),
    )  # fmt: skip
    return out
