from contextlib import nullcontext
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from backend.app.pipeline import spec_safety_adapter as adapter


class SpecRejected(Exception):
    def __init__(self, code):
        self.code = code
        self.user_message = "Fix the specification."
        self.issues = [
            SimpleNamespace(
                path="/skill/summary",
                code=code,
                message="Invalid specification field.",
            )
        ]


class RequestBlocked(Exception):
    category = "fraud_scams"
    user_message = "Request blocked."


class SafetyUnavailable(Exception):
    pass


class DeadlineExceeded(Exception):
    pass


class BudgetExceeded(Exception):
    pass


@dataclass
class Usage:
    cost_usd: float = 0.02
    input_tokens: int = 100
    output_tokens: int = 20
    calls: int = 1


@pytest.fixture
def screening(monkeypatch):
    screen = AsyncMock(
        return_value=SimpleNamespace(
            verdict="allow",
            conditions=[],
        )
    )

    analysis = SimpleNamespace(
        screen_spec=screen,
        SpecRejected=SpecRejected,
        RequestBlocked=RequestBlocked,
        SafetyUnavailable=SafetyUnavailable,
    )

    llm = SimpleNamespace(
        DeadlineExceeded=DeadlineExceeded,
        BudgetExceeded=BudgetExceeded,
    )

    modules = {
        "core.analysis": analysis,
        "core.llm": llm,
    }

    monkeypatch.setattr(
        adapter,
        "import_module",
        lambda name: modules[name],
    )

    context = SimpleNamespace(
        totals=Usage(),
        exhausted=False,
    )

    pipeline = Mock()
    pipeline.budget_context.return_value = nullcontext(context)

    monkeypatch.setattr(
        adapter,
        "get_pipeline",
        lambda: pipeline,
    )

    monkeypatch.setattr(
        adapter,
        "resolve_skill_budget",
        lambda: 0.5,
    )

    return screen, context, pipeline


def test_valid_spec_allowed(screening):
    screen, context, pipeline = screening

    spec = {"skill": {"name": "test-skill"}}

    result = adapter.ensure_manual_spec_safe(
        spec,
        existing_names=["existing-skill"],
        skill_id="test-id",
        spent_usd=0.1,
    )

    assert result["conditions"] == []
    assert result["usage"]["cost_usd"] == 0.02

    screen.assert_awaited_once_with(
        spec,
        existing_names=["existing-skill"],
    )

    pipeline.budget_context.assert_called_once_with(
        "test-id", 0.1
    )


@pytest.mark.parametrize(
    "code",
    ["invalid_spec", "spec_injection", "spec_too_long"],
)
def test_structured_spec_rejection(screening, code):
    screening[0].side_effect = SpecRejected(code)

    with pytest.raises(HTTPException) as error:
        adapter.ensure_manual_spec_safe({})

    assert error.value.status_code == 422
    assert error.value.detail["code"] == code
    assert error.value.detail["issues"][0]["path"] == "/skill/summary"


@pytest.mark.parametrize(
    "exception,status,code",
    [
        (RequestBlocked, 422, "blocked.fraud_scams"),
        (SafetyUnavailable, 503, "provider_unavailable"),
        (DeadlineExceeded, 503, "deadline_exceeded"),
        (BudgetExceeded, 429, "budget_exceeded"),
        (RuntimeError, 503, "provider_unavailable"),
    ],
)
def test_screening_errors(screening, exception, status, code):
    screening[0].side_effect = exception()

    with pytest.raises(HTTPException) as error:
        adapter.ensure_manual_spec_safe({})

    assert error.value.status_code == status
    assert error.value.detail["code"] == code
    assert error.value.usage["cost_usd"] == 0.02


def test_preexisting_budget_exhausted(screening):
    with pytest.raises(HTTPException) as error:
        adapter.ensure_manual_spec_safe({}, spent_usd=0.5)

    assert error.value.status_code == 429
    screening[0].assert_not_called()


def test_budget_exhausted_during_screening(screening):
    screening[1].exhausted = True

    with pytest.raises(HTTPException) as error:
        adapter.ensure_manual_spec_safe({})

    assert error.value.status_code == 429
    assert error.value.detail["code"] == "budget_exceeded"


@pytest.mark.parametrize(
    "condition",
    [
        "authorized_use_only",
        "no_operational_harm",
        "professional_disclaimer",
        "crisis_resources",
        "privacy_protection",
        "age_appropriate",
    ],
)
def test_allowed_conditions_are_preserved(screening, condition):
    screening[0].return_value.conditions = [condition]

    result = adapter.ensure_manual_spec_safe({})

    assert result["conditions"] == [condition]
    assert result["usage"]["cost_usd"] == 0.02


def test_invalid_safety_verdict(screening):
    screening[0].return_value.verdict = "unexpected"

    with pytest.raises(HTTPException) as error:
        adapter.ensure_manual_spec_safe({})

    assert error.value.status_code == 503


# P0-1 (B-02): spec rejections are machine-readable; `detail` is unchanged.


@pytest.mark.parametrize(
    "code",
    ["invalid_spec", "spec_injection", "spec_too_long"],
)
def test_spec_rejection_has_error_code(screening, code):
    screening[0].side_effect = SpecRejected(code)

    with pytest.raises(adapter.ScreeningRejected) as error:
        adapter.ensure_manual_spec_safe({})

    assert error.value.status_code == 422
    assert error.value.error_code == "spec_rejected"
    assert error.value.category is None
    assert error.value.detail["code"] == code
    assert error.value.usage["cost_usd"] == 0.02


def test_blocked_spec_has_error_code_and_category(screening):
    screening[0].side_effect = RequestBlocked()

    with pytest.raises(adapter.ScreeningRejected) as error:
        adapter.ensure_manual_spec_safe({})

    assert error.value.status_code == 422
    assert error.value.error_code == "spec_rejected"
    assert error.value.category == "fraud_scams"
    assert error.value.detail == {
        "code": "blocked.fraud_scams",
        "message": "Request blocked.",
    }


@pytest.mark.parametrize(
    "exception",
    [SafetyUnavailable, DeadlineExceeded, BudgetExceeded, RuntimeError],
)
def test_provider_errors_have_no_safety_code(screening, exception):
    screening[0].side_effect = exception()

    with pytest.raises(adapter.ScreeningRejected) as error:
        adapter.ensure_manual_spec_safe({})

    assert error.value.error_code is None
    assert error.value.category is None
