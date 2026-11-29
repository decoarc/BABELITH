"""Doctor probe: load faster-whisper `tiny` on CUDA (int8_float16) and decode 1 s of silence."""

import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rt_common  # noqa: E402

req_path, out_path = rt_common.parse_args()
rt_common.protect_stdout()

import _cuda_dlls  # noqa: E402

result: dict[str, Any] = {
    "kernel_ok": False,
    "device": None,
    "library_versions": {},
    "cuda_runtime": None,
    "cudnn": None,
    "elapsed_s": 0.0,
    "error": None,
}
start = time.perf_counter()
try:
    result["library_versions"]["dll_dirs"] = _cuda_dlls.register()
    import ctranslate2
    import numpy as np
    from faster_whisper import WhisperModel
    from faster_whisper import __version__ as fw_version

    result["library_versions"].update(
        {"faster_whisper": fw_version, "ctranslate2": ctranslate2.__version__}
    )
    try:
        from importlib.metadata import version

        result["cuda_runtime"] = "cu12 (cublas " + version("nvidia-cublas-cu12") + ")"
        result["cudnn"] = version("nvidia-cudnn-cu12")
    except Exception:  # noqa: BLE001
        pass
    if ctranslate2.get_cuda_device_count() < 1:
        raise RuntimeError("CTranslate2 não encontrou dispositivo CUDA")
    req = rt_common.read_request(req_path)
    models_dir = Path(os.environ["HF_HOME"]).parent
    model_path = Path(req.get("model_path") or models_dir / "faster-whisper-tiny")
    if not model_path.is_dir():
        raise FileNotFoundError(f"modelo do probe ausente: {model_path}")
    model = WhisperModel(str(model_path), device="cuda", compute_type="int8_float16")
    segments, _info = model.transcribe(np.zeros(16000, dtype=np.float32), language="en")
    list(segments)
    result["device"] = "cuda:0"
    result["kernel_ok"] = True
except Exception as e:  # noqa: BLE001
    result["error"] = f"{type(e).__name__}: {e}"
    traceback.print_exc()
result["elapsed_s"] = time.perf_counter() - start
rt_common.write_result(out_path, result)
