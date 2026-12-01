import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from babelith.cli import app


@pytest.mark.ffmpeg
def test_cli_import_json(tmp_path: Path, video_with_audio: Path) -> None:
    ws = tmp_path / "ws 明"
    r = CliRunner().invoke(app, ["--workspace", str(ws), "import", str(video_with_audio), "--json"])
    assert r.exit_code == 0, r.output
    out = json.loads(r.stdout)
    assert out["items"][0]["status"] == "imported" and out["items"][0]["media_id"].startswith(
        "med_"
    )
    assert (ws / "db" / "babelith.sqlite3").is_file()


@pytest.mark.ffmpeg
def test_cli_import_failure_exit_4(tmp_path: Path, video_no_audio: Path) -> None:
    r = CliRunner().invoke(app, ["--workspace", str(tmp_path / "w"), "import", str(video_no_audio)])
    assert r.exit_code == 4
    assert "NO_AUDIO_STREAM" in r.output


def test_cli_import_missing_path_exit_2(tmp_path: Path) -> None:
    r = CliRunner().invoke(
        app, ["--workspace", str(tmp_path / "w"), "import", str(tmp_path / "nada.mp4")]
    )
    assert r.exit_code == 2
