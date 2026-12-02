"""`babelith voices ...`: authorized reference voices for dubbing (spec §5.5, ADR 0006)."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import typer

from babelith.application.calibrate import calibrate_voice
from babelith.cli.common import fail, open_context, workspace_option
from babelith.domain.errors import BabelithError
from babelith.voices.profile import VoiceProfile, add_voice, list_voices

voices_app = typer.Typer(no_args_is_help=True, help="Vozes de referência da dublagem.")


def _summary(v: VoiceProfile) -> dict[str, Any]:
    return {
        "id": v.id, "label": v.label, "locale": v.locale, "reference_sha256": v.reference_sha256,
        "rates": {k: r.model_dump() for k, r in v.rates.items()},
    }  # fmt: skip


@voices_app.command("add")
def add(
    ctx: typer.Context,
    voice_id: str = typer.Argument(..., help="ID da voz (letras, números, - e _)."),
    audio: Path = typer.Option(..., "--audio", help="Gravação de referência (WAV/FLAC, 15–30 s)."),
    text: str = typer.Option(..., "--text", help="Transcrição exata da gravação."),
    consent: str = typer.Option(..., "--consent", help="De quem é a voz e a autorização."),
    label: str = typer.Option("", "--label"),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Copia uma voz autorizada para o workspace (o arquivo original só é lido)."""
    ws = open_context(workspace_option(ctx)).ws
    try:
        v = add_voice(ws.voices_dir, voice_id, audio, text, consent, label)
    except BabelithError as e:
        fail(e)
    if json_output:
        typer.echo(json.dumps(_summary(v), ensure_ascii=False, indent=1))
    else:
        typer.echo(f"voz adicionada: {v.id} (calibre com: babelith voices calibrate {v.id})")


@voices_app.command("list")
def list_command(ctx: typer.Context, json_output: bool = typer.Option(False, "--json")) -> None:
    """Lista as vozes e o ritmo calibrado por engine."""
    ws = open_context(workspace_option(ctx)).ws
    voices = list_voices(ws.voices_dir)
    if json_output:
        typer.echo(json.dumps([_summary(v) for v in voices], ensure_ascii=False, indent=1))
        return
    for v in voices:
        rates = (
            ", ".join(f"{k} {r.mean_sps:.2f} síl/s" for k, r in v.rates.items()) or "sem calibração"
        )
        typer.echo(f"{v.id:24} {v.locale}  {rates}")


@voices_app.command("calibrate")
def calibrate(
    ctx: typer.Context,
    voice_id: str = typer.Argument(..., help="ID da voz (veja babelith voices list)."),
    engine: str = typer.Option("omnivoice", "--engine", help="Engine de TTS (padrão: omnivoice)."),
    model: str | None = typer.Option(None, "--model", help="Modelo da engine (padrão: o 1º)."),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """Mede o ritmo (sílabas/s) da voz nesta engine; usa a GPU: rode no seu terminal."""
    app_ctx = open_context(workspace_option(ctx))
    try:
        r = calibrate_voice(app_ctx, voice_id, engine, model)
    except BabelithError as e:
        fail(e)
    if json_output:
        typer.echo(json.dumps(dataclasses.asdict(r)))
    else:
        typer.echo(f"voz {r.voice_id} em {r.engine_id}: {r.mean_sps:.2f} ± {r.stdev_sps:.2f} "
                   f"sílabas/s ({r.n} frases)")  # fmt: skip
