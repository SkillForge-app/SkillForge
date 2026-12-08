import asyncio
from contextlib import contextmanager

from backend.app.pipeline.runner import RunState, start, answer
from backend.app.pipeline.outcome import StepOutcome


class BudgetPipeline:
    def __init__(self, needs_input=False):
        self.contexts = []
        self.needs_input = needs_input

    @contextmanager
    def budget_context(self, skill_id, spent_usd):
        self.contexts.append((skill_id, spent_usd))
        yield

    async def analyze(self, text, targets):
        return StepOutcome(
            step="analyze",
            status="needs_input" if self.needs_input else "ok",
            value={"questions": []},
            usage={"cost_usd": 0.10},
        )

    async def clarify(self, analyzed, answers):
        return StepOutcome(
            step="clarify",
            status="ok",
            value={"questions": []},
            usage={"cost_usd": 0.20},
        )

    async def design(self, analyzed, existing_names, on_progress=None):
        return StepOutcome(
            step="design",
            status="failed",
            error_code="budget_exceeded",
            user_message="Skill budget exceeded.",
            usage={"cost_usd": 0.0},
        )


def test_budget_passes_between_steps():
    pipeline = BudgetPipeline()
    state = RunState(skill_id="skill-1")

    result = asyncio.run(
        start(pipeline, state, "Create a skill", ["claude"])
    )

    assert pipeline.contexts == [
        ("skill-1", 0.0),
        ("skill-1", 0.10),
    ]

    assert result.status == "failed"
    assert result.error_code == "budget_exceeded"
    assert result.usage["cost_usd"] == 0.10


def test_budget_resumes_after_clarification():
    pipeline = BudgetPipeline(needs_input=True)
    state = RunState(skill_id="skill-2")

    state = asyncio.run(
        start(pipeline, state, "Create a skill", ["claude"])
    )

    assert state.status == "needs_input"
    assert state.usage["cost_usd"] == 0.10

    resumed = BudgetPipeline()

    result = asyncio.run(
        answer(resumed, state, [])
    )

    assert resumed.contexts[0] == ("skill-2", 0.10)
    assert resumed.contexts[1][0] == "skill-2"
    assert abs(resumed.contexts[1][1] - 0.30) < 1e-9

    assert result.error_code == "budget_exceeded"
    assert abs(result.usage["cost_usd"] - 0.30) < 1e-9


def test_core_adapter_enforces_skill_budget(monkeypatch):
    import pytest
    from types import SimpleNamespace

    pytest.importorskip("core.analysis")
    pytest.importorskip("core.pipeline")
    llm = pytest.importorskip("core.llm")

    from backend.app.pipeline.core_adapter import CorePipeline

    monkeypatch.setattr(
        llm,
        "get_limits",
        lambda: SimpleNamespace(skill_budget_usd=0.50),
    )

    pipeline = CorePipeline(fake=True)

    with pipeline.budget_context("budget-test", 0.20):
        llm.check_budget()
        assert llm.current_skill_run().budget_usd == 0.50

    with pytest.raises(llm.BudgetExceeded):
        with pipeline.budget_context("budget-test", 0.50):
            llm.check_budget()

    assert llm.current_skill_run() is None


def test_core_adapter_preserves_step_budget(monkeypatch):
    import pytest
    from types import SimpleNamespace

    pytest.importorskip("core.analysis")
    pytest.importorskip("core.pipeline")
    llm = pytest.importorskip("core.llm")

    from backend.app.pipeline.core_adapter import CorePipeline

    monkeypatch.setattr(
        llm,
        "get_limits",
        lambda: SimpleNamespace(skill_budget_usd=None),
    )

    pipeline = CorePipeline(fake=True)

    from backend.app.core.config import settings

    monkeypatch.setattr(
        settings, "USER_SKILL_BUDGET_USD", 0.25
    )

    with pipeline.budget_context("budget-test", 0.0):
        assert llm.current_skill_run().budget_usd == 0.25
