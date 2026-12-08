from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.app.pipeline import safety_adapter


class RequestBlocked(Exception):
    user_message = "This request cannot be processed."


class BudgetExceeded(Exception):
    pass


@asynccontextmanager
async def deadline(step):
    yield


@pytest.fixture
def safety_modules(monkeypatch):
    analysis = SimpleNamespace(
        RequestBlocked=RequestBlocked,
        screen_request=None,
    )

    llm = SimpleNamespace(
        BudgetExceeded=BudgetExceeded,
        step_deadline=deadline,
    )

    modules = {
        "core.analysis": analysis,
        "core.llm": llm,
    }

    monkeypatch.setattr(
        safety_adapter,
        "import_module",
        lambda name: modules[name],
    )

    return analysis


def test_allowed_request(safety_modules):
    async def screen(text, answers):
        return SimpleNamespace(
            verdict="allow",
            conditions=["privacy_protection"],
        )

    safety_modules.screen_request = screen

    assert safety_adapter.screen_before_job(
        "Create a writing assistant"
    ) == ("privacy_protection",)


def test_blocked_request(safety_modules):
    async def screen(text, answers):
        return SimpleNamespace(
            verdict="block",
            conditions=[],
        )

    safety_modules.screen_request = screen

    with pytest.raises(HTTPException) as exc:
        safety_adapter.screen_before_job("Rejected test request")

    assert exc.value.status_code == 422


def test_unavailable_service(safety_modules):
    async def screen(text, answers):
        raise RuntimeError("Private provider error")

    safety_modules.screen_request = screen

    with pytest.raises(HTTPException) as exc:
        safety_adapter.screen_before_job("Test request")

    assert exc.value.status_code == 503
    assert "Private provider error" not in exc.value.detail


def test_budget_exceeded(safety_modules):
    async def screen(text, answers):
        raise BudgetExceeded()

    safety_modules.screen_request = screen

    with pytest.raises(HTTPException) as exc:
        safety_adapter.screen_before_job("Test request")

    assert exc.value.status_code == 429


def test_invalid_verdict_fails_closed(safety_modules):
    async def screen(text, answers):
        return SimpleNamespace(
            verdict="unknown",
            conditions=[],
        )

    safety_modules.screen_request = screen

    with pytest.raises(HTTPException) as exc:
        safety_adapter.screen_before_job("Test request")

    assert exc.value.status_code == 503


def test_clarification_answers_are_screened(safety_modules):
    answers = [
        {
            "question": "What is the intended purpose?",
            "answer": "Writing assistance",
        }
    ]

    async def screen(text, received):
        assert received == answers
        return SimpleNamespace(
            verdict="allow",
            conditions=[],
        )

    safety_modules.screen_request = screen

    assert safety_adapter.screen_before_job(
        "Create an assistant", answers
    ) == ()


def test_missing_ai_dependency(monkeypatch):
    def missing(name):
        raise ImportError(name)

    monkeypatch.setattr(
        safety_adapter, "import_module", missing
    )

    with pytest.raises(HTTPException) as exc:
        safety_adapter.screen_before_job("Test request")

    assert exc.value.status_code == 503


def test_budgeted_screen_returns_usage(monkeypatch):
    from contextlib import contextmanager
    from dataclasses import dataclass

    @dataclass
    class Totals:
        calls: int = 1
        input_tokens: int = 100
        output_tokens: int = 20
        cost_usd: float = 0.01

    @contextmanager
    def budget_context(skill_id, spent_usd):
        assert skill_id == "test-run"
        assert spent_usd == 0.05
        yield SimpleNamespace(totals=Totals())

    pipeline = SimpleNamespace(
        budget_context=budget_context
    )

    monkeypatch.setattr(
        safety_adapter,
        "screen_before_job",
        lambda *args: ("privacy_protection",),
    )

    from backend.app.core.config import settings

    monkeypatch.setattr(
        settings, "USER_SKILL_BUDGET_USD", 0.5
    )

    result = safety_adapter.budgeted_screen(
        pipeline,
        "Create a writing assistant",
        skill_id="test-run",
        spent_usd=0.05,
    )

    assert result["usage"]["cost_usd"] == 0.01
    assert result["conditions"] == ["privacy_protection"]


def test_budgeted_screen_rejects_missing_context():
    with pytest.raises(HTTPException) as exc:
        safety_adapter.budgeted_screen(
            SimpleNamespace(), "Test request"
        )

    assert exc.value.status_code == 503


def test_budgeted_screen_rejects_exhausted_budget(monkeypatch):
    from backend.app.core.config import settings

    monkeypatch.setattr(
        settings, "USER_SKILL_BUDGET_USD", 0.5
    )

    with pytest.raises(HTTPException) as exc:
        safety_adapter.budgeted_screen(
            SimpleNamespace(),
            "Test request",
            spent_usd=0.5,
        )

    assert exc.value.status_code == 429


@pytest.mark.parametrize("status_code", [422, 429, 503])
def test_rejected_screening_preserves_usage(
    monkeypatch, status_code
):
    from contextlib import contextmanager
    from dataclasses import dataclass

    @dataclass
    class Totals:
        calls: int = 1
        input_tokens: int = 100
        output_tokens: int = 20
        cost_usd: float = 0.02

    @contextmanager
    def budget_context(skill_id, spent_usd):
        yield SimpleNamespace(totals=Totals())

    def reject(*args):
        raise HTTPException(
            status_code=status_code,
            detail="Screening rejected",
        )

    monkeypatch.setattr(
        safety_adapter, "screen_before_job", reject
    )

    pipeline = SimpleNamespace(
        budget_context=budget_context
    )

    with pytest.raises(
        safety_adapter.ScreeningRejected
    ) as exc:
        safety_adapter.budgeted_screen(
            pipeline, "Test request"
        )

    assert exc.value.status_code == status_code
    assert exc.value.usage["calls"] == 1
    assert exc.value.usage["cost_usd"] == 0.02


def test_screening_cannot_enqueue_after_budget_exhaustion(
    monkeypatch,
):
    from contextlib import contextmanager
    from dataclasses import dataclass

    @dataclass
    class Totals:
        calls: int = 1
        input_tokens: int = 100
        output_tokens: int = 20
        cost_usd: float = 0.02

    @contextmanager
    def budget_context(skill_id, spent_usd):
        yield SimpleNamespace(
            totals=Totals(),
            exhausted=True,
        )

    monkeypatch.setattr(
        safety_adapter,
        "screen_before_job",
        lambda *args: (),
    )

    pipeline = SimpleNamespace(
        budget_context=budget_context
    )

    with pytest.raises(
        safety_adapter.ScreeningRejected
    ) as exc:
        safety_adapter.budgeted_screen(
            pipeline, "Test request"
        )

    assert exc.value.status_code == 429
    assert exc.value.usage["cost_usd"] == 0.02
