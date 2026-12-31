from contextlib import contextmanager
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from backend.app.pipeline.outcome import StepOutcome
from backend.app.pipeline.prequeue_analysis import prequeue_analysis
from backend.app.pipeline import prequeue_analysis as adapter


@dataclass
class Totals:
    calls: int = 2
    input_tokens: int = 100
    output_tokens: int = 20
    cost_usd: float = 0.02


@pytest.fixture
def pipeline(monkeypatch):
    monkeypatch.setattr(
        adapter, "resolve_skill_budget", lambda: 0.5
    )

    context = SimpleNamespace(
        totals=Totals(),
        exhausted=False,
    )

    @contextmanager
    def budget_context(*args):
        yield context

    value = {
        "request": "Create a documentation skill",
        "needs_clarification": False,
        "questions": [],
        "safety": {
            "conditions": ["privacy_protection"],
            "prompt_version": 1,
        },
    }

    return SimpleNamespace(
        analyze=AsyncMock(
            return_value=StepOutcome(
                step="analyze",
                status="ok",
                value=value,
            )
        ),
        clarify=AsyncMock(
            return_value=StepOutcome(
                step="clarify",
                status="ok",
                value=value,
            )
        ),
        design=AsyncMock(),
        budget_context=Mock(side_effect=budget_context),
        context=context,
        value=value,
    )


def execute(pipeline, **kwargs):
    return prequeue_analysis(
        pipeline,
        request_text="Create a documentation skill",
        targets=["claude"],
        **kwargs,
    )


def test_allowed_request(pipeline):
    result = execute(pipeline)

    assert result.status == "ok"
    assert result.value["safety"]["conditions"] == [
        "privacy_protection"
    ]
    assert result.usage["cost_usd"] == pytest.approx(0.02)

    pipeline.analyze.assert_awaited_once()
    pipeline.design.assert_not_called()


@pytest.mark.parametrize(
    "status, error_code, expected",
    [
        ("blocked", "blocked.other", 422),
        ("retry_later", "provider_unavailable", 503),
        ("retry_later", "deadline_exceeded", 503),
        ("failed", "budget_exceeded", 429),
        ("failed", "invalid_request", 422),
        ("failed", "internal_error", 503),
    ],
)
def test_rejected_analysis(
    pipeline, status, error_code, expected
):
    pipeline.analyze.return_value = StepOutcome(
        step="analyze",
        status=status,
        error_code=error_code,
    )

    with pytest.raises(HTTPException) as error:
        execute(pipeline)

    assert error.value.status_code == expected
    pipeline.design.assert_not_called()


@pytest.mark.parametrize("clearance", [None, [], "invalid"])
def test_missing_clearance(pipeline, clearance):
    pipeline.value["safety"] = clearance

    with pytest.raises(HTTPException) as error:
        execute(pipeline)

    assert error.value.status_code == 503
    pipeline.design.assert_not_called()


def test_request_mismatch(pipeline):
    pipeline.value["request"] = "Different request"

    with pytest.raises(HTTPException) as error:
        execute(pipeline)

    assert error.value.status_code == 503


def test_budget_exhausted_before_analysis(pipeline):
    with pytest.raises(HTTPException) as error:
        execute(pipeline, spent_usd=0.5)

    assert error.value.status_code == 429
    pipeline.analyze.assert_not_called()


def test_budget_exhausted_after_analysis(pipeline):
    pipeline.context.exhausted = True

    with pytest.raises(HTTPException) as error:
        execute(pipeline)

    assert error.value.status_code == 429


def test_clarification_uses_stored_analysis(pipeline):
    answers = [{"question_id": "q1", "text": "Python"}]

    result = execute(
        pipeline,
        analyzed=pipeline.value,
        answers=answers,
        spent_usd=0.1,
    )

    assert result.status == "ok"

    pipeline.clarify.assert_awaited_once_with(
        pipeline.value, answers
    )
    pipeline.analyze.assert_not_called()
    pipeline.design.assert_not_called()


def test_second_clarification_is_rejected(pipeline):
    pipeline.clarify.return_value = StepOutcome(
        step="clarify",
        status="needs_input",
        value=pipeline.value,
    )

    with pytest.raises(HTTPException) as error:
        execute(pipeline, analyzed=pipeline.value)

    assert error.value.status_code == 503


def test_provider_exception_fails_closed(pipeline):
    pipeline.analyze.side_effect = RuntimeError(
        "PRIVATE_PROVIDER_ERROR"
    )

    with pytest.raises(HTTPException) as error:
        execute(pipeline)

    assert error.value.status_code == 503
    assert "PRIVATE_PROVIDER_ERROR" not in str(error.value.detail)
    pipeline.design.assert_not_called()


# P0-1 (B-02): a blocked analysis says so in a machine-readable way.


@pytest.mark.parametrize(
    "error_code, category",
    [
        ("blocked.fraud_scams", "fraud_scams"),
        ("blocked.self_harm", "self_harm"),
        ("blocked.unknown_new_category", "other"),
        (None, None),
    ],
)
def test_blocked_analysis_is_machine_readable(
    pipeline, error_code, category
):
    pipeline.analyze.return_value = StepOutcome(
        step="analyze",
        status="blocked",
        error_code=error_code,
        user_message="We can't create this skill.",
    )

    with pytest.raises(adapter.ScreeningRejected) as error:
        execute(pipeline)

    assert error.value.status_code == 422
    assert error.value.detail == "We can't create this skill."
    assert error.value.error_code == "request_blocked"
    assert error.value.category == category
    assert error.value.usage["cost_usd"] == pytest.approx(0.02)


@pytest.mark.parametrize(
    "status, error_code",
    [
        ("failed", "invalid_request"),
        ("failed", "budget_exceeded"),
        ("retry_later", "provider_unavailable"),
    ],
)
def test_other_rejections_are_not_safety_blocks(
    pipeline, status, error_code
):
    pipeline.analyze.return_value = StepOutcome(
        step="analyze",
        status=status,
        error_code=error_code,
    )

    with pytest.raises(adapter.ScreeningRejected) as error:
        execute(pipeline)

    assert error.value.error_code is None
    assert error.value.category is None
