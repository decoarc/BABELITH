"""`babelith export` of an M5 dubbing job (ADR 0007 §6): MKV, sidecars, manifest, gates."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from test_worker_dub import create, make_ctx
from typer.testing import CliRunner

from babelith.application.context import AppContext
from babelith.application.worker import Worker
from babelith.cli import app
from babelith.domain.states import JobMode
from babelith.export.verify import video_packet_hash
from babelith.util.hashing import sha256_file

pytestmark = pytest.mark.ffmpeg


def cli(ctx: AppContext, *args: str) -> tuple[int, str]:
    r = CliRunner().invoke(app, ["--workspace", str(ctx.ws.root), *args])
    return r.exit_code, r.output


def export(ctx: AppContext, job_id: str) -> tuple[int, dict[str, Any] | str]:
    code, out = cli(ctx, "export", job_id, "--json")
    if code != 0:
        return code, out
    return code, json.loads(out.strip().splitlines()[-1])


def full_job(tmp_path: Path, media: Path, **tts: Any) -> tuple[AppContext, str]:
    ctx = make_ctx(tmp_path, tts=tts or None)
    job_id = create(ctx, media, JobMode.full)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    return ctx, job_id


def test_full_export_produces_verified_mkv(tmp_path: Path, video_lesson_1min: Path) -> None:
    before = sha256_file(video_lesson_1min)
    ctx, job_id = full_job(tmp_path, video_lesson_1min)
    code, res = export(ctx, job_id)
    assert code == 0 and isinstance(res, dict), res
    names = sorted(Path(p).name for p in res["paths"])
    stem = "aula-video"
    assert names == sorted(
        f"{stem}{s}"
        for s in (
            ".pt-BR.mkv",
            ".pt-BR.srt",
            ".pt-BR.vtt",
            ".en.srt",
            ".en.vtt",
            ".pt-BR.manifest.json",
        )
    )
    manifest = json.loads(Path(res["manifest"]).read_text("utf-8"))
    for f in manifest["files"]:
        path = Path(res["manifest"]).parent / f["name"]
        assert sha256_file(path) == f["sha256"] and path.stat().st_size == f["bytes"]
    assert manifest["checks"]["video_copy"] is True
    assert manifest["checks"]["source_unchanged"] is True
    assert abs(manifest["checks"]["duration_ms_delta"]) <= 100
    assert manifest["source"]["sha256"] == before == sha256_file(video_lesson_1min)
    assert manifest["job_id"] == job_id and manifest["accepted_issues"] == []
    mkv = next(Path(p) for p in res["paths"] if p.endswith(".mkv"))
    assert video_packet_hash(mkv) == video_packet_hash(video_lesson_1min)
    assert res["dropped"] == []


def test_audio_mode_exports_flac_sidecar(tmp_path: Path, video_lesson_1min: Path) -> None:
    ctx = make_ctx(tmp_path)
    job_id = create(ctx, video_lesson_1min, JobMode.audio)
    Worker(ctx, poll_s=0.1).run(until_idle=True)
    code, res = export(ctx, job_id)
    assert code == 0 and isinstance(res, dict), res
    names = {Path(p).name for p in res["paths"]}
    assert "aula-video.pt-BR.dub.flac" in names and not any(n.endswith(".mkv") for n in names)
    manifest = json.loads(Path(res["manifest"]).read_text("utf-8"))
    assert manifest["checks"]["video_copy"] is None


def test_open_blocker_refuses_export(tmp_path: Path, video_lesson_1min: Path) -> None:
    ctx, job_id = full_job(tmp_path, video_lesson_1min, empty_on=["sen_00001"])
    code, out = export(ctx, job_id)
    assert code == 4 and "bloqueios abertos" in str(out)
    code, out = cli(ctx, "jobs", "issues", job_id, "--json")
    (blocker,) = [i for i in json.loads(out) if i["severity"] == "blocker"]
    assert cli(ctx, "jobs", "accept", job_id, blocker["id"], "--reason", "fala muda ok")[0] == 0
    code, res = export(ctx, job_id)
    assert code == 0 and isinstance(res, dict), res
    manifest = json.loads(Path(res["manifest"]).read_text("utf-8"))
    (acc,) = manifest["accepted_issues"]
    assert (acc["id"], acc["code"], acc["reason"]) == (blocker["id"], "TTS_FAILED", "fala muda ok")


def test_changed_source_refused(tmp_path: Path, video_lesson_1min: Path) -> None:
    copy = tmp_path / "cópia.mp4"
    shutil.copyfile(video_lesson_1min, copy)
    ctx, job_id = full_job(tmp_path, copy)
    with copy.open("ab") as f:
        f.write(b"\0")
    code, out = export(ctx, job_id)
    assert code == 2 and "mudou" in str(out)
    assert not list(ctx.ws.exports_dir.rglob("*.mkv"))


def test_second_export_never_overwrites_and_failure_leaves_nothing(
    tmp_path: Path, video_lesson_1min: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, job_id = full_job(tmp_path, video_lesson_1min)
    code, first = export(ctx, job_id)
    assert code == 0 and isinstance(first, dict)
    mkv1 = next(Path(p) for p in first["paths"] if p.endswith(".mkv"))
    digest = sha256_file(mkv1)
    code, second = export(ctx, job_id)
    assert code == 0 and isinstance(second, dict)
    mkv2 = next(Path(p) for p in second["paths"] if p.endswith(".mkv"))
    assert mkv2.name == "aula-video-2.pt-BR.mkv" and sha256_file(mkv1) == digest
    assert {Path(p).name for p in second["paths"]} >= {"aula-video-2.pt-BR.manifest.json"}
    before = sorted(p.name for p in mkv1.parent.iterdir())

    import babelith.export.mux as mux_mod

    def broken(plan: Any, partial: Path) -> Any:
        raise mux_mod.MuxVerificationError("simulada")

    monkeypatch.setattr(mux_mod, "_verify", broken)
    code, out = export(ctx, job_id)
    assert code == 4, out
    assert sorted(p.name for p in mkv1.parent.iterdir()) == before
    assert not list(mkv1.parent.glob("*.partial*"))
