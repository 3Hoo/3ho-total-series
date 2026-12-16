from pathlib import Path
from runpy import run_path
from unittest.mock import MagicMock, Mock

import pytest


GATE = Path(__file__).resolve().parents[2] / "total-board" / "canvas" / "review_gate_node.py"


def run_gate(sheet, *, auto=True, human=True, passed=True, answer="Approve", criteria="edges"):
    canvas = Mock()
    canvas.judge.return_value = MagicMock(__bool__=lambda self: passed, reason="edge check")
    canvas.ask.side_effect = [answer, "repair edges"]
    result = run_path(str(GATE), init_globals={
        "unrealcanvas": canvas,
        "gate_name": "review1-v1",
        "review_sheet_path": str(sheet),
        "criteria": criteria,
        "auto_review": auto,
        "human_review": human,
    })
    return canvas, result


def test_failed_auto_review_cannot_be_overridden(tmp_path):
    sheet = tmp_path / "review.png"
    sheet.write_bytes(b"v1")
    canvas, result = run_gate(sheet, passed=False)
    canvas.ask.assert_not_called()
    assert not result["approved"] and "edge check" in result["feedback"]


def test_missing_evidence_never_requests_approval(tmp_path):
    sheet = tmp_path / "missing.png"
    canvas, result = run_gate(sheet)
    canvas.ask.assert_not_called()
    assert not result["approved"]
    with pytest.raises(ValueError, match="review sheet"):
        run_gate(sheet, auto=False)


def test_decision_and_feedback_follow_evidence_and_criteria(tmp_path):
    sheet = tmp_path / "review.png"
    sheet.write_bytes(b"v1")
    canvas, result = run_gate(sheet, answer="Feedback")
    assert not result["approved"] and result["feedback"] == "repair edges"
    decision, feedback = canvas.ask.call_args_list
    original = decision.kwargs["about"]
    assert feedback.kwargs["about"] == original
    canvas, result = run_gate(sheet)
    assert result["approved"] and canvas.ask.call_args.kwargs["about"] == original
    changed, _ = run_gate(sheet, criteria="seams")
    assert changed.ask.call_args.kwargs["about"] != original
    sheet.write_bytes(b"v2")
    replaced, _ = run_gate(sheet)
    assert replaced.ask.call_args.kwargs["about"] != original


@pytest.mark.parametrize("auto,human", [(True, False), (False, True), (False, False)])
def test_review_policy_does_not_add_extra_checks(tmp_path, auto, human):
    sheet = tmp_path / "review.png"
    sheet.write_bytes(b"v1")
    canvas, result = run_gate(sheet, auto=auto, human=human)
    assert canvas.judge.called == auto
    assert canvas.ask.called == human
    assert result["approved"]
    if not auto and not human:
        assert "SKIPPED" in canvas.show.call_args.kwargs["report"]
