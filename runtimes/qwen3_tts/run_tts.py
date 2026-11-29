"""Qwen3-TTS runtime. CustomVoice model uses a preset speaker; Base model clones a reference.

Request: {"model_path", "model_id", "model_revision", "locale", "seed", "out_dir",
          "voice": {"preset", "reference_wav", "reference_text"}, "params": {"instruct"},
          "items": [{"id","text","target_ms"}]}
Qwen3-TTS has no duration control: target_ms is ignored (supports_duration_control=false).
"""

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))

import rt_common  # noqa: E402

req_path, out_path = rt_common.parse_args()
rt_common.protect_stdout()

import soundfile as sf  # noqa: E402
import torch  # noqa: E402
from qwen_tts import Qwen3TTSModel  # noqa: E402

LANG = {"pt": "Portuguese", "en": "English", "zh": "Chinese"}
req = rt_common.read_request(req_path)
params: dict[str, Any] = dict(req.get("params") or {})
voice: dict[str, Any] = req.get("voice") or {}
language = LANG[req.get("locale", "pt-BR").split("-")[0]]
out_dir = Path(req["out_dir"])
out_dir.mkdir(parents=True, exist_ok=True)
warnings: list[str] = []

with rt_common.Stopwatch() as load_sw:
    model = Qwen3TTSModel.from_pretrained(
        req["model_path"], device_map="cuda:0", dtype=torch.bfloat16
    )
    clone_prompt = None
    if voice.get("reference_wav"):
        clone_prompt = model.create_voice_clone_prompt(
            ref_audio=voice["reference_wav"], ref_text=voice.get("reference_text")
        )

items_out: list[dict[str, Any]] = []
with rt_common.Stopwatch() as infer_sw:
    for n, item in enumerate(req["items"]):
        torch.manual_seed(int(req.get("seed", 0)) + n)
        if clone_prompt is not None:
            wavs, sr = model.generate_voice_clone(
                text=item["text"], language=language, voice_clone_prompt=clone_prompt
            )
        else:
            wavs, sr = model.generate_custom_voice(
                text=item["text"],
                language=language,
                speaker=voice.get("preset") or "Ryan",
                instruct=params.get("instruct") or None,
            )
        wav = out_dir / f"{item['id']}.wav"
        sf.write(str(wav), wavs[0], sr, subtype="PCM_16")
        items_out.append({"id": item["id"], "wav_path": str(wav), "sample_rate": int(sr)})
        print(f"[qwen3_tts] {n + 1}/{len(req['items'])}", file=sys.stderr)

if any(i.get("target_ms") for i in req["items"]):
    warnings.append("target_ms ignorado: Qwen3-TTS não tem controle de duração")
rt_common.write_result(
    out_path,
    {
        "schema_version": 1,
        "engine_id": "qwen3_tts",
        "model_revision": req.get("model_revision", "unknown"),
        "supports_duration_control": False,
        "params": params,
        "load_s": load_sw.elapsed_s,
        "infer_s": infer_sw.elapsed_s,
        "warnings": warnings,
        "items": items_out,
    },
)
