"""Doctor check that runs a runtime's probe.py (real GPU kernel test)."""

from datetime import UTC, datetime
from pathlib import Path

from babelith.doctor.models import CheckResult, CheckStatus
from babelith.runtimes.invoke import RuntimeInvocationError, default_launcher, run_runtime


def _launcher(runtimes_root: Path, name: str) -> list[str]:
    return default_launcher(runtimes_root, name)


def is_provisioned(runtime_dir: Path) -> bool:
    return (runtime_dir / "uv.lock").exists() and (runtime_dir / ".venv").exists()


def check_runtime(
    name: str, runtimes_root: Path, workspace: Path, timeout_s: float = 180
) -> CheckResult:
    check_id = f"runtime:{name}"
    if not is_provisioned(runtimes_root / name):
        return CheckResult(
            id=check_id, status=CheckStatus.NOT_RUN, message="runtime não provisionado"
        )
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
    work_dir = workspace / "doctor" / name / stamp
    try:
        result = run_runtime(
            name,
            "probe.py",
            {},
            work_dir,
            workspace,
            timeout_s,
            runtimes_root,
            launcher=_launcher(runtimes_root, name),
        )
    except RuntimeInvocationError as e:
        return CheckResult(
            id=check_id,
            status=CheckStatus.FAIL,
            code="ENGINE_INCOMPATIBLE",
            message=f"probe falhou: {e}",
        )
    out = result.output
    if out.get("kernel_ok") is True:
        return CheckResult(
            id=check_id,
            status=CheckStatus.PASS,
            message=f"kernel ok em {out.get('device')}",
            data=out,
        )
    return CheckResult(
        id=check_id,
        status=CheckStatus.FAIL,
        code="ENGINE_INCOMPATIBLE",
        message=f"kernel falhou: {out.get('error')}",
        data=out,
    )


def discover_runtimes(runtimes_root: Path) -> list[str]:
    if not runtimes_root.is_dir():
        return []
    return sorted(
        d.name
        for d in runtimes_root.iterdir()
        if d.is_dir() and not d.name.startswith("_") and (d / "probe.py").exists()
    )
