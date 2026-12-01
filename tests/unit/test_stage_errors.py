from pathlib import Path
from typing import Any

import pytest

from babelith.application.stages import StageContext, run_asr_chunk
from babelith.domain.errors import BabelithError, ErrorCode
from babelith.infrastructure.db.models import Chunk, Job, MediaAsset, Task
from babelith.infrastructure.workspace import Workspace


class _Runtime:
    def __init__(self, out: Path) -> None:
        self.out = out

    def request(self, payload: dict[str, Any]) -> dict[str, Any]:
        bad = (
            '{"schema_version": 1, "segments": '
            '[{"start_ms": 0, "end_ms": 5, "text": "segredo da aula"}]}'
        )
        Path(payload["output_path"]).write_text(bad, encoding="utf-8")
        return {}


def test_invalid_asr_output_error_has_no_lesson_text(tmp_path: Path) -> None:
    ctx = StageContext(
        ws=Workspace(tmp_path), media=MediaAsset(), job=Job(source_locale="auto"), task=Task(),
        work_dir=tmp_path, inputs={"audio_16k": tmp_path / "a.wav"}, params={},
        runtime=_Runtime(tmp_path),  # type: ignore[arg-type]
        chunk=Chunk(core_start_ms=0, core_end_ms=1000, read_start_ms=0, read_end_ms=1000),
    )  # fmt: skip
    with pytest.raises(BabelithError) as e:
        run_asr_chunk(ctx)
    assert e.value.code is ErrorCode.INVALID_OUTPUT
    assert "segredo" not in e.value.message and "missing" in e.value.message
