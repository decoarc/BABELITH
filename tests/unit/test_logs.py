import json
import logging
from pathlib import Path

from sqlalchemy.orm import Session

from babelith.application.events import emit_event
from babelith.infrastructure.db.models import Task
from babelith.infrastructure.logs import redact, setup_logging
from babelith.infrastructure.workspace import Workspace


def test_redact_nested() -> None:
    out = redact({"stage": "asr", "segments": [{"text": "segredo"}], "meta": {"dub_text": "abc"}})
    assert out == {
        "stage": "asr",
        "segments": "<redacted:1 items>",
        "meta": {"dub_text": "<redacted:3 chars>"},
    }
    assert redact([{"prompt": "x"}, 3]) == [{"prompt": "<redacted:1 chars>"}, 3]


def test_log_lines_are_json_and_redacted(tmp_path: Path) -> None:
    ws = Workspace.open(tmp_path)
    setup_logging(ws)
    setup_logging(ws)  # idempotente: não duplica handlers
    logging.getLogger("babelith.t").info("x 明", extra={"payload": {"text": "aula secreta"}})
    for h in logging.getLogger("babelith").handlers:
        h.flush()
    lines = (ws.logs_dir / "babelith.log").read_text("utf-8").splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["msg"] == "x 明" and rec["level"] == "INFO" and "aula secreta" not in lines[0]
    assert rec["payload"] == {"text": "<redacted:12 chars>"}


def test_emit_event_stores_redacted(db_session: Session, task: Task) -> None:
    ev = emit_event(
        db_session, task.job_id, "task_succeeded", {"text_raw": "aula", "n": 2}, task.id
    )
    assert ev.id is not None
    assert json.loads(ev.payload_json) == {"text_raw": "<redacted:4 chars>", "n": 2}
