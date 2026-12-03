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


@pytest.fixture(scope="session")
def video_two_audio_chapters(media_dir: Path) -> Path:
    """3 s video with two audio streams (eng + untagged) and one chapter."""
    meta = media_dir / "chapters.txt"
    meta.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=3000\n"
                    "title=Intro\n", encoding="utf-8")  # fmt: skip
    out = media_dir / "duas faixas 明.mkv"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc=duration=3:size=160x120:rate=25",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=3:sample_rate=48000",
        "-f", "lavfi", "-i", "sine=frequency=660:duration=3:sample_rate=48000",
        "-f", "ffmetadata", "-i", str(meta),
        "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map_chapters", "3",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "flac",
        "-metadata:s:a:0", "language=eng",
        str(out),
    )  # fmt: skip
    return out


@pytest.fixture(scope="session")
def video_lesson_1min(media_dir: Path) -> Path:
    """60 s lesson stand-in: testsrc at 10 fps + the ``audio_1min`` tone as AAC."""
    out = media_dir / "aula video 明.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc=duration=60:size=160x120:rate=10",
        "-f", "lavfi", "-i", "sine=frequency=330:duration=60:sample_rate=16000",
        "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(out),
    )  # fmt: skip
    return out
