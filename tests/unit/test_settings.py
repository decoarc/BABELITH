from pathlib import Path

import pytest
from pydantic import ValidationError

from babelith.config.settings import ExecutionSettings, load_profile, load_settings
from babelith.infrastructure.workspace import Workspace

PROFILES = Path(__file__).resolve().parents[2] / "config" / "profiles"


def test_settings_defaults(tmp_path: Path) -> None:
    s = load_settings(Workspace.open(tmp_path))
    e = s.execution
    assert e.engine_stall_timeout_seconds == 300 and e.engine_heartbeat_seconds == 10
    assert e.stage_max_occupancy_minutes == 30 and e.max_attempts == 3
    assert e.min_free_disk_mb == 2048 and e.offline is True and e.gpu_concurrency == 1


def test_settings_validation() -> None:
    with pytest.raises(ValidationError):
        ExecutionSettings(max_attempts=0)
    with pytest.raises(ValidationError):
        ExecutionSettings.model_validate({"allow_remote_providers": True})
    with pytest.raises(ValidationError):
        ExecutionSettings.model_validate({"gpu_concurrency": 2})
    with pytest.raises(ValidationError):
        ExecutionSettings(engine_heartbeat_seconds=0)


def test_settings_file_overrides(tmp_path: Path) -> None:
    ws = Workspace.open(tmp_path)
    (ws.root / "config.yaml").write_text(
        "schema_version: 1\nexecution:\n  max_attempts: 5\n", encoding="utf-8"
    )
    assert load_settings(ws).execution.max_attempts == 5
    (ws.root / "config.yaml").write_text("schema_version: 1\nbogus: 1\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_settings(ws)


def test_profiles_load() -> None:
    assert load_profile("fake", PROFILES).stages == {
        "extract_audio": "ffmpeg",
        "asr": "fake_asr",
        "translate": "fake_mt",
        "adapt": "fake_adapt",
        "tts": "fake_tts",
    }
    assert load_profile("balanced", PROFILES).stages["asr"] == "faster_whisper"


def test_m6_defaults_and_bounds() -> None:
    e = ExecutionSettings()
    assert e.workspace_quota_mb is None and e.workspace_high_water == 0.9
    assert e.recovery_verify_sample == 0.02 and e.recovery_verify_max_mb == 2048
    assert e.gc_safety_hours == 24 and e.failed_tmp_retention_days == 7
    for bad in ({"workspace_high_water": 0}, {"recovery_verify_sample": 1.5},
                {"workspace_quota_mb": 0}, {"gc_safety_hours": -1}):  # fmt: skip
        with pytest.raises(ValidationError):
            ExecutionSettings.model_validate(bad)
