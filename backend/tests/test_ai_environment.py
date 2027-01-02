"""AI's environment profile in the worker (backend/app/pipeline/ai_environment.py).

The first tests use stand-ins for the ai/ package, so they run everywhere. The last ones need the
real package (core.ops, core.pipeline): they run where ai/ is installed (the worker image's
environment, devops compose.yml), and are skipped elsewhere, like test_pipeline_budget.py's."""

import asyncio
import contextlib
import logging
import os
import sys
import types
from types import SimpleNamespace

import pytest

from backend.app.pipeline import ai_environment
from backend.app.pipeline.core_adapter import PipelineUnavailable

PROFILE_VARS = (
    "SKILLFORGE_LLM_BACKEND",
    "SKILLFORGE_RETRIEVER",
    "SKILLFORGE_VECTOR_STORE",
    "SKILLFORGE_SEARCH",
)


@pytest.fixture(autouse=True)
def fresh():
    ai_environment.reset_for_tests()
    # apply_environment() sets the backend variables that are unset (os.environ.setdefault).
    # monkeypatch.delenv records nothing for an unset variable, so they are put back by hand.
    before = {name: os.environ.get(name) for name in PROFILE_VARS}
    yield
    for name, value in before.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value
    ai_environment.reset_for_tests()


def stand_in(monkeypatch, env="production", budget=0.50):
    calls = []
    settings = SimpleNamespace(
        apply_environment=lambda: calls.append("apply"),
        env_name=lambda: env,
    )
    llm = SimpleNamespace(
        get_limits=lambda: SimpleNamespace(
            skill_budget_usd=budget, step_budget_usd={"design": 0.30}
        )
    )
    modules = {"core.ops.settings": settings, "core.llm": llm}

    def fake_import(name):
        calls.append(f"import {name}")
        return modules[name]

    monkeypatch.setattr(ai_environment, "import_ai_module", fake_import)
    return calls


# ------------------------------------------------------------------ stand-ins for ai/


def test_real_mode_applies_the_profile_once_per_process(monkeypatch, caplog):
    monkeypatch.setenv("SKILLFORGE_PIPELINE", "real")
    calls = stand_in(monkeypatch)
    caplog.set_level(logging.INFO, "skillforge.ai_environment")

    assert ai_environment.apply_ai_environment() == "production"
    assert ai_environment.apply_ai_environment() == "production"

    assert calls.count("apply") == 1
    assert "profile production applied: skill budget 0.5 USD" in caplog.text


def test_an_unset_pipeline_is_real_mode(monkeypatch):
    # Backend's get_pipeline() runs the real pipeline unless SKILLFORGE_PIPELINE says fake.
    monkeypatch.delenv("SKILLFORGE_PIPELINE", raising=False)
    calls = stand_in(monkeypatch)
    assert ai_environment.apply_ai_environment() == "production"
    assert "apply" in calls


def test_fake_mode_applies_nothing(monkeypatch):
    monkeypatch.setenv("SKILLFORGE_PIPELINE", "fake")
    calls = stand_in(monkeypatch)
    assert ai_environment.apply_ai_environment() is None
    assert calls == []


def test_without_core_ops_nothing_is_applied_and_it_says_so(monkeypatch, caplog):
    monkeypatch.setenv("SKILLFORGE_PIPELINE", "real")

    def missing(name):
        raise PipelineUnavailable("Required AI dependency is unavailable.")

    monkeypatch.setattr(ai_environment, "import_ai_module", missing)
    assert ai_environment.apply_ai_environment() is None
    assert "step budgets and deadlines are not in force" in caplog.text


def test_the_design_jobs_apply_it_before_the_pipeline_is_made(monkeypatch):
    from backend.app.services import design_runs

    order = []
    marked = []
    monkeypatch.setattr(design_runs, "apply_ai_environment", lambda: order.append("apply"))

    def get_pipeline():
        order.append("pipeline")
        raise RuntimeError("stop here")

    monkeypatch.setattr(design_runs, "get_pipeline", get_pipeline)
    monkeypatch.setattr(design_runs, "retry_initialization", lambda factory: factory())
    monkeypatch.setattr(design_runs, "get_current_job", lambda: None)
    monkeypatch.setattr(design_runs, "_is_current_queue_execution", lambda *a, **k: True)
    monkeypatch.setattr(design_runs, "_read_design_platform", lambda run_id: "claude")
    monkeypatch.setattr(design_runs, "_read_design_cost", lambda run_id: 0.0)
    monkeypatch.setattr(design_runs, "_mark_pipeline_initialization_failed", marked.append)
    monkeypatch.setattr(
        design_runs,
        "observe_queue_job",
        lambda *a: contextlib.nullcontext(SimpleNamespace(platform=None, status=None)),
    )
    run_id = "00000000-0000-0000-0000-000000000001"

    design_runs._execute_start_job_locked(run_id)
    design_runs._execute_answers_job_locked(run_id, [])

    assert order == ["apply", "pipeline", "apply", "pipeline"]
    assert len(marked) == 2  # a pipeline that can't start still fails the run cleanly


def test_the_benchmark_budget_comes_from_the_applied_profile(monkeypatch):
    from backend.app import benchmark_worker

    applied = []
    monkeypatch.setattr(ai_environment, "apply_ai_environment", lambda: applied.append(1))
    for budget, expected in ((0.50, 0.50), (None, None)):
        llm = types.ModuleType("core.llm")
        llm.get_limits = lambda budget=budget: SimpleNamespace(skill_budget_usd=budget)
        monkeypatch.setitem(sys.modules, "core", types.ModuleType("core"))
        monkeypatch.setitem(sys.modules, "core.llm", llm)
        # None used to be float(None): a TypeError for every benchmark run without a profile.
        assert benchmark_worker.get_ai_budget_limit() == expected
    assert len(applied) == 2


# ------------------------------------------------------------------ the real ai/ package


@pytest.fixture
def real_ai(monkeypatch):
    settings = pytest.importorskip("core.ops.settings")
    pytest.importorskip("core.pipeline")
    llm = pytest.importorskip("core.llm")
    from core.ops.events import set_sample_rate

    monkeypatch.setenv("SKILLFORGE_PIPELINE", "real")
    yield settings, llm
    llm.set_limits(llm.Limits())
    set_sample_rate(0.0)
    llm.load_config.cache_clear()


def test_production_puts_ais_budgets_and_deadlines_in_force(real_ai, monkeypatch):
    _, llm = real_ai
    monkeypatch.setenv("SKILLFORGE_ENV", "production")

    assert ai_environment.apply_ai_environment() == "production"

    limits = llm.get_limits()
    assert limits.skill_budget_usd == 0.50
    assert dict(limits.step_budget_usd) == {"analyze": 0.10, "clarify": 0.10, "design": 0.30}
    assert dict(limits.step_timeout_s) == {"analyze": 120, "clarify": 120, "design": 600}


def test_a_run_over_the_production_budget_stops_with_budget_exceeded(real_ai, monkeypatch):
    """Backend's own cap set high: only AI's profile can stop this run."""
    _, llm = real_ai
    from backend.app.core.config import settings
    from backend.app.pipeline.core_adapter import CorePipeline
    from backend.app.pipeline.runner import RunState, start

    monkeypatch.setattr(settings, "USER_SKILL_BUDGET_USD", 5.0)
    # The canned passages (no database): set, so the profile's store default can't change them.
    monkeypatch.setenv("SKILLFORGE_RETRIEVER", "fake")
    monkeypatch.setattr("core.knowledge.retrieval._retriever", None)

    def run():
        async def go():
            with llm.use_fake(llm.FakeGateway(cost_usd=0.20)):
                return await start(
                    CorePipeline(fake=False),
                    RunState(skill_id="be-ai-environment-budget"),
                    "A skill that writes press releases",
                    ["claude"],
                )

        return asyncio.run(go())

    unlimited = run()  # no profile: AI's limits are unset
    assert unlimited.status == "completed", unlimited.error_code

    monkeypatch.setenv("SKILLFORGE_ENV", "production")
    assert ai_environment.apply_ai_environment() == "production"
    stopped = run()
    assert stopped.status == "failed"
    assert stopped.error_code == "budget_exceeded"
    assert stopped.usage["cost_usd"] < unlimited.usage["cost_usd"]
