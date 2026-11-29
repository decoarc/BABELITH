"""Individual environment checks."""

import platform
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path, PureWindowsPath

from babelith.doctor.models import CheckResult, CheckStatus

Runner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        stdin=subprocess.DEVNULL,
        check=False,
    )


def check_python() -> CheckResult:
    version = platform.python_version()
    exe = sys.executable
    data = {
        "version": version,
        "executable": exe,
        "implementation": platform.python_implementation(),
    }
    lowered = exe.lower()
    if "msys" in lowered or "mingw" in lowered:
        return CheckResult(
            id="python",
            status=CheckStatus.FAIL,
            code="PYTHON_INCOMPATIBLE",
            message="Python do MSYS2/mingw não suporta wheels CUDA; use o Python do uv.",
            data=data,
        )
    if sys.version_info[:2] != (3, 12):
        return CheckResult(
            id="python",
            status=CheckStatus.FAIL,
            code="PYTHON_INCOMPATIBLE",
            message=f"Núcleo requer Python 3.12, encontrado {version}.",
            data=data,
        )
    return CheckResult(id="python", status=CheckStatus.PASS, message=f"Python {version}", data=data)


def check_binary(name: str, runner: Runner = _run) -> CheckResult:
    try:
        proc = runner([name, "-hide_banner", "-version"])
    except (OSError, subprocess.SubprocessError) as e:
        return CheckResult(
            id=name,
            status=CheckStatus.FAIL,
            code="DEPENDENCY_MISSING",
            message=f"{name} não encontrado no PATH ({e}).",
        )
    if proc.returncode != 0:
        return CheckResult(
            id=name,
            status=CheckStatus.FAIL,
            code="DEPENDENCY_MISSING",
            message=f"{name} saiu com código {proc.returncode}.",
            data={"stderr": proc.stderr[-500:]},
        )
    prefix = f"{name} version "
    version: str | None = None
    configuration: str | None = None
    for line in proc.stdout.splitlines():
        if version is None and line.startswith(prefix):
            version = line[len(prefix) :].split(" ", 1)[0]
        elif line.startswith("configuration:"):
            configuration = line[len("configuration:") :].strip()
    return CheckResult(
        id=name,
        status=CheckStatus.PASS,
        message=f"{name} {version}",
        data={"version": version, "configuration": configuration},
    )


def check_disk(path: Path, warn_below_gb: float = 30.0) -> CheckResult:
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    free_gb = usage.free / 1024**3
    data = {
        "path": str(path),
        "free_gb": round(free_gb, 1),
        "total_gb": round(usage.total / 1024**3, 1),
    }
    if free_gb < warn_below_gb:
        return CheckResult(
            id="disk",
            status=CheckStatus.WARN,
            code="LOW_DISK",
            message=f"{free_gb:.1f} GB livres (< {warn_below_gb:g} GB).",
            data=data,
        )
    return CheckResult(
        id="disk", status=CheckStatus.PASS, message=f"{free_gb:.1f} GB livres", data=data
    )


_SYNC_ENV_VARS = ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
_SYNC_COMPONENTS = ("dropbox", "google drive", "my drive")


def _norm(p: str) -> str:
    return str(PureWindowsPath(p)).rstrip("\\").lower()


def _is_synced(path: Path, roots: list[str]) -> bool:
    s = _norm(str(path))
    if any(s == r or s.startswith(r + "\\") for r in roots):
        return True
    parts = [part.lower() for part in PureWindowsPath(str(path)).parts]
    return any(part.startswith("onedrive") or part in _SYNC_COMPONENTS for part in parts)


def check_sync_folders(paths: Mapping[str, Path], env: Mapping[str, str]) -> CheckResult:
    roots = [_norm(env[v]) for v in _SYNC_ENV_VARS if env.get(v)]
    hits = {k: str(p) for k, p in paths.items() if _is_synced(p, roots)}
    if hits:
        return CheckResult(
            id="sync_folders",
            status=CheckStatus.WARN,
            code="SYNC_FOLDER",
            message="Caminhos em pasta sincronizada (OneDrive/Dropbox/Google Drive): "
            + ", ".join(hits),
            data={"paths": hits},
        )
    return CheckResult(
        id="sync_folders",
        status=CheckStatus.PASS,
        message="Nenhum caminho em pasta sincronizada",
        data={"paths": {}},
    )


def check_nvidia_smi(runner: Runner = _run) -> CheckResult:
    cmd = [
        "nvidia-smi",
        "--query-gpu=name,driver_version,memory.total,memory.used",
        "--format=csv,noheader,nounits",
    ]
    try:
        proc = runner(cmd)
    except (OSError, subprocess.SubprocessError) as e:
        return CheckResult(
            id="gpu",
            status=CheckStatus.WARN,
            code="GPU_NOT_FOUND",
            message=f"nvidia-smi indisponível ({e}).",
        )
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    if proc.returncode != 0 or not lines:
        return CheckResult(
            id="gpu",
            status=CheckStatus.WARN,
            code="GPU_NOT_FOUND",
            message=f"nvidia-smi falhou (código {proc.returncode}).",
            data={"stderr": proc.stderr[-500:]},
        )
    name, driver, total, used = (x.strip() for x in lines[0].split(","))
    data = {
        "name": name,
        "driver": driver,
        "memory_total_mb": int(total),
        "memory_used_mb": int(used),
    }
    return CheckResult(
        id="gpu",
        status=CheckStatus.PASS,
        message=f"{name}, driver {driver}, {used}/{total} MB",
        data=data,
    )
