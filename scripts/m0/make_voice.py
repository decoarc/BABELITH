"""Create a synthetic, license-clean PT-BR reference voice from a Qwen3-TTS CustomVoice preset.

uv run python scripts/m0/make_voice.py --preset Aiden --id synth-aiden-ptbr --sample zh_10min

Writes <ws>/voices/<id>/{reference.wav, voice.yaml}. No real person's voice is used.
"""

from __future__ import annotations

import argparse
import shutil

import yaml
from common import M0Context, run_stage

from babelith.bench.records import new_run_id

REFERENCE_TEXT = (
    "Olá! Nesta aula vamos estudar o desenho de linha. Primeiro observamos as formas grandes, "
    "depois cuidamos dos detalhes, com calma e atenção."
)
MODEL = "qwen3-tts-1.7b-customvoice"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", default="Aiden")
    ap.add_argument("--id", required=True)
    ap.add_argument("--sample", required=True, help="amostra só para o registro do benchmark")
    a = ap.parse_args(argv)

    ctx = M0Context.load()
    vdir = ctx.workspace / "voices" / a.id
    vdir.mkdir(parents=True, exist_ok=False)
    model_dir = ctx.workspace / "models" / MODEL
    rev = (model_dir / ".revision").read_text("utf-8").strip()
    run_id = new_run_id()
    tmp = ctx.out_dir(run_id) / "voice"
    request = {
        "model_path": str(model_dir),
        "model_id": MODEL,
        "model_revision": rev,
        "locale": "pt-BR",
        "seed": 7,
        "out_dir": str(tmp),
        "voice": {"preset": a.preset, "reference_wav": None, "reference_text": None},
        "params": {},
        "items": [{"id": "reference", "text": REFERENCE_TEXT, "target_ms": None}],
    }
    out, record = run_stage(
        ctx, "voice_ref", "qwen3_tts", "run_tts.py", request, ctx.corpus.get(a.sample),
        f"qwen3_tts:{MODEL}", rev, {"preset": a.preset}, run_id=run_id, duration_s=10.0,
    )  # fmt: skip
    ctx.append(record)
    ref = vdir / "reference.wav"
    shutil.copyfile(out["items"][0]["wav_path"], ref)
    voice = {
        "id": a.id,
        "label": f"Sintética PT-BR (Qwen3-TTS preset {a.preset})",
        "engine_id": "qwen3_tts",
        "preset": a.preset,
        "reference_wav": str(ref),
        "reference_text": REFERENCE_TEXT,
        "consent_note": (
            f"Voz sintética gerada pelo preset '{a.preset}' do Qwen3-TTS-12Hz-1.7B-CustomVoice "
            "(Apache-2.0). Nenhuma voz de pessoa real foi gravada ou clonada."
        ),
    }
    (vdir / "voice.yaml").write_text(yaml.safe_dump(voice, allow_unicode=True), "utf-8")
    print(f"voz: {vdir / 'voice.yaml'}")


if __name__ == "__main__":
    main()
