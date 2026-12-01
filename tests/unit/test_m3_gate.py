import copy
from typing import Any

from babelith.bench.m3_gate import evaluate_m3_gate, render_markdown


def _snap() -> dict[str, Any]:
    return {
        "job_id": "job_a", "locale": "en", "target_locale": "pt-BR", "offset_ms": 1_000,
        "segments": [
            {"text_normalized": "Draw 3 circles.", "excluded": False},
            {"text_normalized": "made up", "excluded": True},
            {"text_normalized": "Now the gesture drawing.", "excluded": False},
        ],
        "sentences": [
            {"id": "sen_00000", "text": "Draw 3 circles.", "start_ms": 0, "end_ms": 2_000},
            {"id": "sen_00001", "text": "Now the gesture drawing.", "start_ms": 3_000,
             "end_ms": 6_000},
        ],
        "translations": [
            {"id": "sen_00000", "start_ms": 0, "source_text": "Draw 3 circles.",
             "translated_text": "Desenhe 3 círculos.", "status": "ok", "codes": []},
            {"id": "sen_00001", "start_ms": 3_000, "source_text": "Now the gesture drawing.",
             "translated_text": "Agora o desenho gestual.", "status": "ok", "codes": []},
        ],
        "glossary": [{"source": "gesture drawing", "source_locale": "en",
                      "preferred": "desenho gestual"}],
        "issues": [],
        "target_cues": [[1_000, 3_000], [4_000, 7_000]],
        "reuse": {"asr_attempts_run": 0},
        "exports": [{"path": f"/x/a.{e}", "size": 10} for e in
                    ("en.srt", "en.vtt", "pt-BR.srt", "pt-BR.vtt")],
    }  # fmt: skip


def test_all_checks_pass_on_a_good_snapshot() -> None:
    assert all(evaluate_m3_gate(_snap()).values())


def test_coverage_ids() -> None:
    s = _snap()
    s["translations"].pop()
    assert not evaluate_m3_gate(s)["coverage_ids"]
    s = _snap()
    s["translations"][1].update(translated_text=None, status="missing")
    assert not evaluate_m3_gate(s)["coverage_ids"]  # missing without an issue
    s["issues"].append({"code": "TRANSLATION_MISSING", "start_ms": 3_000})
    assert evaluate_m3_gate(s)["coverage_ids"]


def test_unflagged_number_or_glossary_violation() -> None:
    s = _snap()
    s["translations"][0]["translated_text"] = "Desenhe três círculos."
    assert not evaluate_m3_gate(s)["no_unflagged_number_or_glossary_violation"]
    s["issues"].append({"code": "TRANSLATION_CHECK", "start_ms": 0})
    assert evaluate_m3_gate(s)["no_unflagged_number_or_glossary_violation"]
    s = _snap()
    s["translations"][1]["translated_text"] = "Agora o desenho de gesto."
    assert not evaluate_m3_gate(s)["no_unflagged_number_or_glossary_violation"]


def test_no_loss_in_sentences() -> None:
    s = _snap()
    s["sentences"][1]["text"] = "Now the drawing."
    assert not evaluate_m3_gate(s)["no_loss_in_sentences"]
    s = _snap()
    s["locale"] = "zh-CN"
    s["segments"] = [{"text_normalized": "先画", "excluded": False},
                     {"text_normalized": "线稿。", "excluded": False}]  # fmt: skip
    s["sentences"] = [{"id": "sen_00000", "text": "先画线稿。", "start_ms": 0, "end_ms": 2_000}]
    s["translations"] = s["translations"][:1]
    s["translations"][0]["source_text"] = "先画线稿。"
    s["translations"][0]["translated_text"] = "Primeiro o lineart."
    assert evaluate_m3_gate(s)["no_loss_in_sentences"]


def test_cues_within_units() -> None:
    s = _snap()
    s["target_cues"].append([3_500, 4_100])  # starts inside the gap between units
    assert not evaluate_m3_gate(s)["cues_within_units"]
    s = _snap()
    s["target_cues"][0] = [1_000, 4_200]  # crosses into the next unit
    assert not evaluate_m3_gate(s)["cues_within_units"]


def test_target_reused_asr() -> None:
    s = _snap()
    s["reuse"] = {"asr_attempts_run": 2}
    assert not evaluate_m3_gate(s)["target_reused_asr"]
    s["reuse"] = None
    assert not evaluate_m3_gate(s)["target_reused_asr"]  # not run is not a pass


def test_sidecars_exported() -> None:
    s = _snap()
    s["exports"] = s["exports"][:3]
    assert not evaluate_m3_gate(s)["sidecars_exported"]
    s = _snap()
    s["exports"][0]["size"] = 0
    assert not evaluate_m3_gate(s)["sidecars_exported"]


def test_markdown_has_no_lesson_text() -> None:
    s = copy.deepcopy(_snap())
    md = render_markdown(s, evaluate_m3_gate(s), {"units": 2})
    assert "PASS" in md and "circles" not in md and "círculos" not in md


def test_gate_script_never_prints_issue_text() -> None:
    from pathlib import Path

    ps1 = (Path(__file__).resolve().parents[2] / "scripts" / "m3" / "gate_run.ps1").read_text(
        "utf-8"
    )
    for line in ps1.splitlines():
        if '"issues"' in line:
            assert '"--json"' in line and "Out-Host" not in line, line
