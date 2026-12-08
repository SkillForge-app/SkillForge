import pytest

from backend.app.pipeline.outcome import StepOutcome
from backend.app.pipeline.runner import (
    RunState,
    _apply_analysis,
)


@pytest.mark.parametrize("status", ["ok", "needs_input"])
def test_safety_conditions_are_preserved(status):
    state = RunState(
        safety_conditions=["privacy_protection"]
    )

    outcome = StepOutcome(
        step="analyze",
        status=status,
        value={
            "safety": {
                "conditions": ["authorized_use_only"],
                "prompt_version": 3,
            }
        },
    )

    _apply_analysis(state, outcome)

    expected = [
        "authorized_use_only",
        "privacy_protection",
    ]

    assert state.safety_conditions == expected
    assert state.analyzed["safety"]["conditions"] == expected


def test_missing_clearance_fails_closed():
    state = RunState(
        safety_conditions=["privacy_protection"]
    )

    outcome = StepOutcome(
        step="analyze",
        status="ok",
        value={"questions": []},
    )

    assert _apply_analysis(state, outcome) is False
    assert state.status == "failed"
    assert state.error_code == "missing_safety_clearance"
    assert state.analyzed is None


def test_safety_conditions_are_not_duplicated():
    state = RunState(
        safety_conditions=["privacy_protection"]
    )

    outcome = StepOutcome(
        step="clarify",
        status="ok",
        value={
            "safety": {
                "conditions": ["privacy_protection"],
                "prompt_version": 3,
            }
        },
    )

    assert _apply_analysis(state, outcome) is True
    assert state.safety_conditions == ["privacy_protection"]
