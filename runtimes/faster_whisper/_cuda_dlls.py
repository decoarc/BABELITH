"""Make the pip-installed NVIDIA DLLs (cuBLAS, cuDNN) loadable on Windows. Import first."""

import os
import sys
from pathlib import Path


def register() -> list[str]:
    added: list[str] = []
    if sys.platform != "win32":
        return added
    for base in map(Path, sys.path):
        nvidia = base / "nvidia"
        if not nvidia.is_dir():
            continue
        for bin_dir in sorted(nvidia.glob("*/bin")):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
            added.append(str(bin_dir))
    return added
