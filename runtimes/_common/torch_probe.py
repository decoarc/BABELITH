"""Shared doctor probe for torch-based runtimes: a real CUDA kernel, not just driver detection."""

from __future__ import annotations

import importlib.metadata
import time
import traceback
from pathlib import Path
from typing import Any

import rt_common


def run(packages: list[str]) -> None:
    _req_path, out_path = rt_common.parse_args()
    rt_common.protect_stdout()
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
        import torch

        for p in ["torch", *packages]:
            try:
                result["library_versions"][p] = importlib.metadata.version(p)
            except importlib.metadata.PackageNotFoundError:
                result["library_versions"][p] = None
        result["cuda_runtime"] = torch.version.cuda
        cudnn = torch.backends.cudnn.version() if torch.backends.cudnn.is_available() else None
        result["cudnn"] = str(cudnn) if cudnn is not None else None
        if not torch.cuda.is_available():
            raise RuntimeError("torch.cuda.is_available() == False")
        a = torch.randn(512, 512, device="cuda", dtype=torch.float16)
        b = (a @ a).float().sum().item()
        torch.cuda.synchronize()
        if b != b:  # NaN
            raise RuntimeError("matmul produziu NaN")
        result["device"] = f"cuda:0 ({torch.cuda.get_device_name(0)})"
        result["kernel_ok"] = True
    except Exception as e:  # noqa: BLE001
        result["error"] = f"{type(e).__name__}: {e}"
        traceback.print_exc()
    result["elapsed_s"] = time.perf_counter() - start
    rt_common.write_result(Path(out_path), result)
