import copy
from typing import Any

from babelith.bench.m4_gate import evaluate_m4_gate, gate_metrics, render_markdown


def _unit(uid: str, status: str, tr: str, dub: str, budget: int = 5_000) -> dict[str, Any]:
    return {"id": uid, "adaptation_status": status, "translated_text": tr, "dub_text": dub,
            "budget_ms": budget, "compression": 0.8}  # fmt: skip


def _snap() -> dict[str, Any]:
    return {
        "job_id": "job_a", "target_locale": "pt-BR", "audio_duration_ms": 60_000,
        "rate_sps": 5.5, "tolerance": 1.05, "glossary_terms": ["desenho gestual"],
        "units": [
            _unit("sen_00000", "passthrough", "Desenhe 3 círculos.", "Desenhe 3 círculos."),
            _unit("sen_00001", "adapted",
                  "Então agora vamos fazer com calma o desenho gestual de 30 segundos.",
                  "Agora o desenho gestual de 30 segundos."),
            _unit("sen_00002", "manual", "Não feche a camada.", "Texto livre do usuário."),
        ],
        "report": {"units": 3, "tts_failed": 0, "over_window": 1, "missing_translation": 0,
                   "adaptation": {"passthrough": {"count": 1, "pct": 33.3}}},
        "issues": [{"code": "DUB_OVER_WINDOW", "severity": "warning"}],
        "preview": {"duration_ms": 60_010, "sample_rate": 48_000},
        "edit": {"unit_id": "sen_00002", "synthesized": 1},
    }  # fmt: skip


def test_all_checks_pass_on_a_good_snapshot() -> None:
    checks = evaluate_m4_gate(_snap())
    assert checks and all(checks.values()), checks


def test_tts_failed() -> None:
    s = _snap()
    s["report"]["tts_failed"] = 1
    assert not evaluate_m4_gate(s)["no_tts_failed"]
    s = _snap()
    s["issues"].append({"code": "TTS_FAILED", "severity": "blocker"})
    assert not evaluate_m4_gate(s)["no_tts_failed"]


def test_preview_duration_and_rate() -> None:
    for preview in ({"duration_ms": 60_100, "sample_rate": 48_000},
                    {"duration_ms": 60_000, "sample_rate": 24_000}, None):  # fmt: skip
        s = _snap()
        s["preview"] = preview
        assert not evaluate_m4_gate(s)["preview_duration"]


def test_edit_synthesizes_one() -> None:
    for edit in ({"unit_id": "sen_00002", "synthesized": 3}, None):
        s = _snap()
        s["edit"] = edit
        assert not evaluate_m4_gate(s)["edit_synthesized_one"]


def test_adaptation_rule_violation() -> None:
    for dub in (
        "Agora o desenho gestual.",  # number dropped
        "Agora o rascunho de 30 segundos.",  # glossary term dropped
        "现在画 30 秒",
    ):  # wrong language
        s = _snap()
        s["units"][1]["dub_text"] = dub
        assert not evaluate_m4_gate(s)["adaptation_rules"], dub
    s = _snap()  # a manual edit is the user's word: never judged
    s["units"][2]["dub_text"] = "Feche a camada."
    assert evaluate_m4_gate(s)["adaptation_rules"]


def test_metrics_and_markdown_have_no_lesson_text() -> None:
    s = _snap()
    m = gate_metrics(s)
    assert m["issues_by_code"] == {"DUB_OVER_WINDOW": 1} and m["report"]["units"] == 3
    md = render_markdown(s, evaluate_m4_gate(copy.deepcopy(s)), m)
    assert "PASS" in md and all(u["dub_text"] not in md for u in s["units"])
    assert all(u["translated_text"] not in md for u in s["units"])
