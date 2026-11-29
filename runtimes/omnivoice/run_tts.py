"""OmniVoice TTS runtime (voice cloning from an authorized reference; optional fixed duration).

Request: {"model_path", "model_id", "model_revision", "locale", "seed", "out_dir",
          "voice": {"preset", "reference_wav", "reference_text"},
          "params": {"num_step", "use_target_ms": bool, "speed"},
          "items": [{"id","text","target_ms"}]}
The core always measures the real duration; this runtime never reports one.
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
from omnivoice import OmniVoice  # noqa: E402

SR = 24000
req = rt_common.read_request(req_path)
params: dict[str, Any] = dict(req.get("params") or {})
voice: dict[str, Any] = req.get("voice") or {}
out_dir = Path(req["out_dir"])
out_dir.mkdir(parents=True, exist_ok=True)
num_step = int(params.get("num_step", 32))
use_target = bool(params.get("use_target_ms", True))
speed = params.get("speed")
warnings: list[str] = []

with rt_common.Stopwatch() as load_sw:
    model = OmniVoice.from_pretrained(req["model_path"], device_map="cuda:0", dtype=torch.float16)
    prompt = None
    if voice.get("reference_wav"):
        prompt = model.create_voice_clone_prompt(
            ref_audio=voice["reference_wav"], ref_text=voice.get("reference_text")
        )
    else:
        warnings.append("sem voz de referência: OmniVoice gera voz aleatória")

items_out: list[dict[str, Any]] = []
with rt_common.Stopwatch() as infer_sw:
    for n, item in enumerate(req["items"]):
        torch.manual_seed(int(req.get("seed", 0)) + n)
        kw: dict[str, Any] = {"text": item["text"], "num_step": num_step, "language": "pt"}
        if prompt is not None:
            kw["voice_clone_prompt"] = prompt
        if use_target and item.get("target_ms"):
            kw["duration"] = item["target_ms"] / 1000
        elif speed is not None:
            kw["speed"] = float(speed)
        audio = model.generate(**kw)[0]
        wav = out_dir / f"{item['id']}.wav"
        sf.write(str(wav), audio, SR, subtype="PCM_16")
        items_out.append({"id": item["id"], "wav_path": str(wav), "sample_rate": SR})
        print(f"[omnivoice] {n + 1}/{len(req['items'])}", file=sys.stderr)

rt_common.write_result(
    out_path,
    {
        "schema_version": 1,
        "engine_id": "omnivoice",
        "model_revision": req.get("model_revision", "unknown"),
        "supports_duration_control": True,
        "params": {"num_step": num_step, "use_target_ms": use_target, "speed": speed},
        "load_s": load_sw.elapsed_s,
        "infer_s": infer_sw.elapsed_s,
        "warnings": warnings,
        "items": items_out,
    },
)
