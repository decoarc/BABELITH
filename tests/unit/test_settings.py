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
