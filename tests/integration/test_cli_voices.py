import json
from pathlib import Path

from fixtures.db import make_media
from typer.testing import CliRunner

from babelith.cli import app
from babelith.cli.common import open_context


def _run(ws: Path, *args: str) -> tuple[int, str]:
    r = CliRunner().invoke(app, ["--workspace", str(ws), *args])
    return r.exit_code, r.output


def test_voices_add_list_and_duplicate(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    wav = tmp_path / "gravação.wav"
    wav.write_bytes(b"RIFF fake wav")
    code, out = _run(ws, "voices", "add", "eu", "--audio", str(wav), "--text", "Olá, turma.",
                     "--consent", "minha própria voz", "--json")  # fmt: skip
    assert code == 0, out
    v = json.loads(out)
    assert v["id"] == "eu" and len(v["reference_sha256"]) == 64
    code, out = _run(ws, "voices", "list", "--json")
    assert code == 0 and [x["id"] for x in json.loads(out)] == ["eu"]
    code, out = _run(ws, "voices", "add", "eu", "--audio", str(wav), "--text", "x",
                     "--consent", "y")  # fmt: skip
    assert code == 5


def test_jobs_create_dub_with_voice_and_no_adaptation(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ctx = open_context(ws)
    with ctx.session() as s:
        mid = make_media(s).id
    ctx.db.dispose()
    code, out = _run(ws, "jobs", "create", "--media", mid, "--target", "pt-BR", "--mode", "audio",
                     "--voice", "sumida", "--json")  # fmt: skip
    assert code == 2 and "sumida" in out
    code, out = _run(ws, "jobs", "create", "--media", mid, "--target", "pt-BR", "--mode", "audio",
                     "--no-adaptation", "--json")  # fmt: skip
    assert code == 0, out
    ctx = open_context(ws)
    with ctx.session() as s:
        from babelith.application.jobs import get_job

        snap = json.loads(get_job(s, json.loads(out)["id"]).profile_snapshot_json)
    ctx.db.dispose()
    assert snap["adaptation"] == {"enabled": False} and snap["voice"]["id"] == "none"


def test_calibrate_with_fake_tts_saves_the_rate(tmp_path: Path) -> None:
    import pytest

    pytest.importorskip("soundfile")
    ws = tmp_path / "ws"
    wav = tmp_path / "ref.wav"
    wav.write_bytes(b"RIFF fake wav")
    assert _run(ws, "voices", "add", "eu", "--audio", str(wav), "--text", "Olá.",
                "--consent", "minha voz")[0] == 0  # fmt: skip
    code, out = _run(ws, "voices", "calibrate", "eu", "--engine", "fake_tts", "--json")
    assert code == 0, out
    r = json.loads(out)
    assert r["engine_id"] == "fake_tts" and r["n"] == 20
    assert abs(r["mean_sps"] - 6.0) < 0.3 and r["stdev_sps"] >= 0  # the fake speaks 6 syl/s
    code, out = _run(ws, "voices", "list", "--json")
    rates = json.loads(out)[0]["rates"]
    assert abs(rates["fake_tts"]["mean_sps"] - r["mean_sps"]) < 1e-9

    ctx = open_context(ws)  # a dub job with this voice plans with the calibrated rate
    with ctx.session() as s:
        mid = make_media(s).id
    ctx.db.dispose()
    code, out = _run(ws, "jobs", "create", "--media", mid, "--target", "pt-BR", "--mode", "audio",
                     "--profile", "fake", "--voice", "eu", "--json")  # fmt: skip
    assert code == 0, out
    ctx = open_context(ws)
    with ctx.session() as s:
        from babelith.application.jobs import get_job

        snap = json.loads(get_job(s, json.loads(out)["id"]).profile_snapshot_json)
    ctx.db.dispose()
    assert snap["voice"]["calibrated"] and snap["voice"]["rate_sps"] == r["mean_sps"]


def test_calibrate_unknown_engine_or_voice(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    assert _run(ws, "voices", "calibrate", "ninguem", "--engine", "fake_tts")[0] == 2
    wav = tmp_path / "ref.wav"
    wav.write_bytes(b"RIFF fake wav")
    _run(ws, "voices", "add", "eu", "--audio", str(wav), "--text", "Olá.", "--consent", "eu")
    assert _run(ws, "voices", "calibrate", "eu", "--engine", "hy_mt2")[0] == 2  # not a TTS
