import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.app.optimization_worker import generate_candidates


def make_item(rank, needs_analysis=False):
    return SimpleNamespace(
        priority=SimpleNamespace(
            rank=rank,
            area="procedure_detail",
        ),
        needs_benchmark_analysis=needs_analysis,
    )



def mock_candidate_ai_dependencies(monkeypatch):
    from contextlib import nullcontext
    from dataclasses import dataclass

    from backend.app.pipeline import optimization_adapter

    class SpecRejected(Exception):
        pass

    class RequestBlocked(Exception):
        pass

    class SafetyUnavailable(Exception):
        pass

    class BudgetExceeded(Exception):
        pass

    @dataclass
    class Usage:
        calls: int = 1
        errors: int = 0
        input_tokens: int = 0
        output_tokens: int = 0
        cost_usd: float = 0.0

    monkeypatch.setattr(
        optimization_adapter,
        "candidate_safety_exceptions",
        lambda: (
            SpecRejected,
            RequestBlocked,
            SafetyUnavailable,
            BudgetExceeded,
        ),
    )

    monkeypatch.setattr(
        optimization_adapter,
        "candidate_usage_context",
        lambda: nullcontext(Usage()),
    )


def test_generate_candidates_respects_limit(monkeypatch):
    mock_candidate_ai_dependencies(monkeypatch)
    candidate = SimpleNamespace(
        spec=SimpleNamespace(
            model_dump=lambda **kwargs: {"skill": "test"}
        ),
        safety=SimpleNamespace(
            verdict="allow",
            conditions=[],
        ),
    )

    generator = AsyncMock(return_value=candidate)

    monkeypatch.setattr(
        "backend.app.pipeline.optimization_adapter.generate_optimized_candidate",
        generator,
    )

    plan = SimpleNamespace(
        work_items=[make_item(i) for i in range(1, 6)]
    )

    result = asyncio.run(
        generate_candidates({}, plan, max_candidates=3)
    )

    assert len(result) == 3
    assert generator.await_count == 3


def test_generate_candidates_skips_missing_analysis(monkeypatch):
    mock_candidate_ai_dependencies(monkeypatch)
    generator = AsyncMock()

    monkeypatch.setattr(
        "backend.app.pipeline.optimization_adapter.generate_optimized_candidate",
        generator,
    )

    plan = SimpleNamespace(
        work_items=[make_item(1, needs_analysis=True)]
    )

    result = asyncio.run(
        generate_candidates({}, plan)
    )

    assert result == []
    generator.assert_not_awaited()


@pytest.mark.parametrize("limit", [0, 4, -1])
def test_generate_candidates_rejects_invalid_limit(limit):
    plan = SimpleNamespace(work_items=[])

    with pytest.raises(ValueError):
        asyncio.run(
            generate_candidates(
                {},
                plan,
                max_candidates=limit,
            )
        )


def test_evaluate_candidate_compares_reports(monkeypatch):
    from dataclasses import dataclass
    from unittest.mock import Mock

    from backend.app.optimization_worker import evaluate_candidate

    @dataclass
    class Report:
        status: str = "completed"

    runner = AsyncMock(return_value=(Report(), []))

    comparison = Mock(
        return_value={"status": "baseline_retained"}
    )

    monkeypatch.setattr(
        "backend.app.pipeline.evaluation_adapter.run_benchmark",
        runner,
    )

    monkeypatch.setattr(
        "backend.app.pipeline.optimization_adapter.compare_evaluation_reports",
        comparison,
    )

    baseline = {"status": "completed"}

    result = asyncio.run(
        evaluate_candidate(
            object(),
            "candidate instructions",
            baseline,
        )
    )

    assert result["report"]["status"] == "completed"
    assert len(result["report"]["instructions_hash"]) == 64
    assert result["comparison"]["status"] == "baseline_retained"

    runner.assert_awaited_once()
    comparison.assert_called_once_with(
        baseline,
        result["report"],
        calibration=None,
    )


@pytest.mark.parametrize("concurrency", [0, 9, -1])
def test_evaluate_candidate_rejects_invalid_concurrency(concurrency):
    from backend.app.optimization_worker import evaluate_candidate

    with pytest.raises(ValueError):
        asyncio.run(
            evaluate_candidate(
                object(),
                "instructions",
                {},
                concurrency=concurrency,
            )
        )


def test_execute_optimization_run_completes(monkeypatch):
    from contextlib import contextmanager
    from dataclasses import dataclass
    from unittest.mock import Mock
    from uuid import uuid4

    from backend.app.core.config import settings
    from backend.app.optimization_worker import execute_optimization_run

    @dataclass
    class Usage:
        cost_usd: float = 0.0
        calls: int = 2

    @contextmanager
    def fake_skill_run(*args, **kwargs):
        yield SimpleNamespace(totals=Usage())

    run = SimpleNamespace(
        id=uuid4(),
        status="running",
    )

    db = Mock()

    evaluation = SimpleNamespace(
        id=uuid4(),
        live=False,
    )

    context = {
        "evaluation": evaluation,
        "config": {},
    }

    monkeypatch.setattr(
        settings,
        "OPTIMIZATION_ENABLED",
        True,
    )

    monkeypatch.setattr(
        "backend.app.optimization_worker.prepare_optimization_context",
        Mock(return_value=context),
    )

    monkeypatch.setattr(
        "backend.app.optimization_worker.process_optimization_candidates",
        AsyncMock(
            return_value=[
                {
                    "priority_rank": 1,
                    "status": "accepted",
                    "comparison": {
                        "status": "baseline_retained",
                        "reasons": [],
                        "criteria": {"critical_items": []},
                    },
                }
            ]
        ),
    )

    monkeypatch.setattr(
        "backend.app.benchmark_worker.get_ai_budget_limit",
        lambda: 5.0,
    )

    monkeypatch.setattr(
        "backend.app.services.usage_limits.resolve_skill_budget",
        lambda *args: 5.0,
    )

    monkeypatch.setattr(
        "backend.app.pipeline.evaluation_adapter.backend_env_name",
        lambda: "BE22_TEST_AI_BACKEND",
    )

    monkeypatch.setattr(
        "backend.app.pipeline.evaluation_adapter.set_gateway",
        Mock(),
    )

    monkeypatch.setattr(
        "backend.app.pipeline.evaluation_adapter.skill_run",
        fake_skill_run,
    )

    execute_optimization_run(db, run)

    assert run.status == "completed"
    assert run.completed_at is not None
    assert run.summary["candidate_count"] == 1
    assert run.summary["decision"] == "baseline_retained"
    assert run.summary["promotion_allowed"] is False
    assert run.best_spec_version_id is None
    assert run.usage["calls"] == 2

    db.commit.assert_called_once()


def test_execute_optimization_run_rejects_live(monkeypatch):
    from unittest.mock import Mock

    from backend.app.core.config import settings
    from backend.app.optimization_worker import execute_optimization_run

    monkeypatch.setattr(
        settings,
        "OPTIMIZATION_ENABLED",
        True,
    )

    monkeypatch.setattr(
        "backend.app.optimization_worker.prepare_optimization_context",
        Mock(
            return_value={
                "evaluation": SimpleNamespace(live=True),
                "config": {},
            }
        ),
    )

    with pytest.raises(ValueError, match="Live optimization"):
        execute_optimization_run(Mock(), Mock())


def test_execute_optimization_run_rejects_disabled(monkeypatch):
    from unittest.mock import Mock

    from backend.app.core.config import settings
    from backend.app.optimization_worker import execute_optimization_run

    monkeypatch.setattr(
        settings,
        "OPTIMIZATION_ENABLED",
        False,
    )

    with pytest.raises(RuntimeError, match="disabled"):
        execute_optimization_run(Mock(), Mock())


def test_optimization_queue_submission(monkeypatch):
    from unittest.mock import Mock
    from uuid import uuid4

    from backend.app.api.routes.optimizations import create_optimization
    from backend.app.core.config import settings
    from backend.app.schemas.optimization import OptimizationRunCreate

    payload = OptimizationRunCreate(
        spec_version_id=uuid4(),
        evaluation_run_id=uuid4(),
    )

    db = Mock()

    monkeypatch.setattr(
        settings,
        "OPTIMIZATION_ENABLED",
        True,
    )

    monkeypatch.setattr(
        "backend.app.pipeline.optimization_adapter.optimizer_available",
        lambda: True,
    )

    monkeypatch.setattr(
        "backend.app.api.routes.optimizations.validate_optimization_request",
        Mock(return_value=Mock(live=False)),
    )

    enqueue = Mock()

    monkeypatch.setattr(
        "backend.app.queues.skills_queue.enqueue",
        enqueue,
    )

    def refresh(run):
        run.id = uuid4()

    db.refresh.side_effect = refresh

    admin = Mock(id=uuid4())
    quota = Mock()

    monkeypatch.setattr(
        "backend.app.api.routes.optimizations.enforce_user_quota",
        quota,
    )

    run = create_optimization(payload, db, user=admin)

    assert run.status == "queued"
    quota.assert_called_once_with(admin.id)
    assert run.spec_version_id == payload.spec_version_id
    assert run.evaluation_run_id == payload.evaluation_run_id

    db.add.assert_called_once_with(run)
    db.commit.assert_called_once()

    enqueue.assert_called_once()

    args = enqueue.call_args.args
    kwargs = enqueue.call_args.kwargs

    assert args[0] == (
        "backend.app.optimization_worker.run_optimization_job"
    )
    assert args[1] == str(run.id)
    assert kwargs["job_timeout"] == (
        settings.OPTIMIZATION_JOB_TIMEOUT_SECONDS
    )
    assert callable(kwargs["on_failure"])
    assert "trace_context" in kwargs["meta"]


def test_optimization_queue_failure(monkeypatch):
    from unittest.mock import Mock
    from uuid import uuid4

    from fastapi import HTTPException

    from backend.app.api.routes.optimizations import create_optimization
    from backend.app.core.config import settings
    from backend.app.schemas.optimization import OptimizationRunCreate

    payload = OptimizationRunCreate(
        spec_version_id=uuid4(),
        evaluation_run_id=uuid4(),
    )

    db = Mock()

    monkeypatch.setattr(
        settings,
        "OPTIMIZATION_ENABLED",
        True,
    )

    monkeypatch.setattr(
        "backend.app.pipeline.optimization_adapter.optimizer_available",
        lambda: True,
    )

    monkeypatch.setattr(
        "backend.app.api.routes.optimizations.validate_optimization_request",
        Mock(return_value=Mock(live=False)),
    )

    monkeypatch.setattr(
        "backend.app.queues.skills_queue.enqueue",
        Mock(side_effect=RuntimeError("Redis unavailable")),
    )

    def refresh(run):
        run.id = uuid4()

    db.refresh.side_effect = refresh

    admin = Mock(id=uuid4())
    quota = Mock()

    monkeypatch.setattr(
        "backend.app.api.routes.optimizations.enforce_user_quota",
        quota,
    )

    with pytest.raises(HTTPException) as exc:
        create_optimization(payload, db, user=admin)

    assert exc.value.status_code == 503

    run = db.add.call_args.args[0]

    assert run.status == "failed"
    assert run.completed_at is not None
    assert "queue_unavailable" in run.error_message
    assert db.commit.call_count == 2


def test_screening_preserves_usage_context():
    import asyncio
    from contextvars import ContextVar

    usage_context = ContextVar("test_usage", default=None)

    def sync_screening():
        async def screen():
            return usage_context.get()

        return asyncio.run(screen())

    async def execute():
        token = usage_context.set("optimization-run")

        try:
            return await asyncio.to_thread(sync_screening)
        finally:
            usage_context.reset(token)

    assert asyncio.run(execute()) == "optimization-run"


def test_optimization_quota_exceeded(monkeypatch):
    from unittest.mock import Mock
    from uuid import uuid4

    from fastapi import HTTPException

    from backend.app.api.routes.optimizations import create_optimization
    from backend.app.core.config import settings
    from backend.app.schemas.optimization import OptimizationRunCreate

    payload = OptimizationRunCreate(
        spec_version_id=uuid4(),
        evaluation_run_id=uuid4(),
    )

    db = Mock()
    admin = Mock(id=uuid4())

    monkeypatch.setattr(settings, "OPTIMIZATION_ENABLED", True)

    monkeypatch.setattr(
        "backend.app.pipeline.optimization_adapter.optimizer_available",
        lambda: True,
    )

    monkeypatch.setattr(
        "backend.app.api.routes.optimizations.validate_optimization_request",
        Mock(return_value=Mock(live=False)),
    )

    quota = Mock(
        side_effect=HTTPException(
            status_code=429,
            detail="Usage quota exceeded.",
            headers={"Retry-After": "60"},
        )
    )

    monkeypatch.setattr(
        "backend.app.api.routes.optimizations.enforce_user_quota",
        quota,
    )

    enqueue = Mock()

    monkeypatch.setattr(
        "backend.app.queues.skills_queue.enqueue",
        enqueue,
    )

    with pytest.raises(HTTPException) as exc:
        create_optimization(payload, db, user=admin)

    assert exc.value.status_code == 429
    assert exc.value.headers == {"Retry-After": "60"}

    quota.assert_called_once_with(admin.id)
    db.add.assert_not_called()
    db.commit.assert_not_called()
    enqueue.assert_not_called()


def test_failed_optimization_preserves_usage():
    from unittest.mock import Mock
    from uuid import uuid4

    from backend.app.optimization_worker import fail_optimization_run

    run_id = uuid4()

    run = Mock(
        id=run_id,
        status="running",
        usage={},
    )

    db = Mock()
    db.scalar.return_value = run

    usage = {
        "calls": 3,
        "errors": 1,
        "input_tokens": 100,
        "output_tokens": 50,
        "cost_usd": 0.12,
    }

    fail_optimization_run(
        db,
        run_id,
        usage=usage,
    )

    assert run.status == "failed"
    assert run.usage == usage
    assert run.completed_at is not None
    assert "worker_failure" in run.error_message

    db.rollback.assert_called_once()
    db.commit.assert_called_once()


def test_failed_optimization_preserves_terminal_status():
    from unittest.mock import Mock
    from uuid import uuid4

    from backend.app.optimization_worker import fail_optimization_run

    run = Mock(
        status="completed",
        usage={"cost_usd": 0.05},
    )

    db = Mock()
    db.scalar.return_value = run

    fail_optimization_run(
        db,
        uuid4(),
        usage={"cost_usd": 0.12},
    )

    assert run.status == "completed"
    assert run.usage == {"cost_usd": 0.05}

    db.commit.assert_not_called()

@pytest.mark.parametrize(
    "failure_index",
    [0, 1],
)
def test_candidate_rejection_continues(monkeypatch, failure_index):
    from backend.app import optimization_worker
    from backend.app.pipeline import optimization_adapter

    class SpecRejected(Exception):
        code = "invalid_spec"

    class RequestBlocked(Exception):
        category = "blocked_request"

    class SafetyUnavailable(Exception):
        pass

    class BudgetExceeded(Exception):
        pass

    exceptions = (
        SpecRejected,
        RequestBlocked,
        SafetyUnavailable,
        BudgetExceeded,
    )

    monkeypatch.setattr(
        optimization_adapter,
        "candidate_safety_exceptions",
        lambda: exceptions,
    )

    evidence = {
        "spec_data": {"skill": "test"},
        "safety": {"verdict": "allow", "conditions": []},
        "generation_usage": {"cost_usd": 0.0},
    }

    generator = AsyncMock(
        side_effect=[exceptions[failure_index](), evidence]
    )

    monkeypatch.setattr(
        optimization_adapter,
        "generate_candidate_with_evidence",
        generator,
    )

    plan = SimpleNamespace(
        work_items=[
            SimpleNamespace(
                priority=SimpleNamespace(rank=i, area="test"),
                needs_benchmark_analysis=False,
            )
            for i in (1, 2)
        ]
    )

    results = asyncio.run(
        optimization_worker.generate_candidates(
            object(),
            plan,
        )
    )

    assert results[0]["status"] == "rejected"
    assert results[1]["status"] == "accepted"
    assert generator.await_count == 2


@pytest.mark.parametrize(
    "failure_name",
    ["safety_unavailable", "budget_exceeded"],
)
def test_candidate_generation_stops(monkeypatch, failure_name):
    from backend.app import optimization_worker
    from backend.app.pipeline import optimization_adapter

    class SpecRejected(Exception):
        pass

    class RequestBlocked(Exception):
        pass

    class SafetyUnavailable(Exception):
        pass

    class BudgetExceeded(Exception):
        pass

    monkeypatch.setattr(
        optimization_adapter,
        "candidate_safety_exceptions",
        lambda: (
            SpecRejected,
            RequestBlocked,
            SafetyUnavailable,
            BudgetExceeded,
        ),
    )

    failure = (
        SafetyUnavailable
        if failure_name == "safety_unavailable"
        else BudgetExceeded
    )

    generator = AsyncMock(side_effect=failure())

    monkeypatch.setattr(
        optimization_adapter,
        "generate_candidate_with_evidence",
        generator,
    )

    plan = SimpleNamespace(
        work_items=[
            SimpleNamespace(
                priority=SimpleNamespace(rank=i, area="test"),
                needs_benchmark_analysis=False,
            )
            for i in (1, 2, 3)
        ]
    )

    if failure_name == "safety_unavailable":
        with pytest.raises(SafetyUnavailable):
            asyncio.run(
                optimization_worker.generate_candidates(object(), plan)
            )
    else:
        results = asyncio.run(
            optimization_worker.generate_candidates(object(), plan)
        )

        assert len(results) == 1
        assert results[0]["rejection_code"] == "budget_exceeded"

    assert generator.await_count == 1


def test_exhausted_generation_budget_prevents_evaluation(monkeypatch):
    from backend.app import optimization_worker

    candidates = [
        {
            "priority_rank": 1,
            "area": "test",
            "status": "accepted",
        },
        {
            "priority_rank": 2,
            "area": "test",
            "status": "rejected",
            "rejection_code": "budget_exceeded",
        },
    ]

    monkeypatch.setattr(
        optimization_worker,
        "generate_candidates",
        AsyncMock(return_value=candidates),
    )

    evaluator = AsyncMock()

    monkeypatch.setattr(
        optimization_worker,
        "evaluate_candidate",
        evaluator,
    )

    context = {
        "evaluation": SimpleNamespace(live=False),
        "config": {},
        "original": object(),
        "plan": object(),
    }

    results = asyncio.run(
        optimization_worker.process_optimization_candidates(
            object(),
            context,
        )
    )

    assert len(results) == 2
    assert all(item["status"] == "rejected" for item in results)
    assert all(
        item["rejection_code"] == "budget_exceeded"
        for item in results
    )
    evaluator.assert_not_awaited()


def test_candidate_reuses_ai_safety_clearance(monkeypatch):
    from unittest.mock import Mock

    from backend.app import optimization_worker
    from backend.app.pipeline import spec_safety_adapter
    from backend.app.services import job_safety

    candidate = {
        "priority_rank": 1,
        "area": "test",
        "status": "accepted",
        "spec_data": {"skill": "test"},
        "safety": {"verdict": "allow", "conditions": []},
        "generation_usage": {"cost_usd": 0.0},
    }

    monkeypatch.setattr(
        optimization_worker,
        "generate_candidates",
        AsyncMock(return_value=[candidate]),
    )

    clearance = Mock()

    monkeypatch.setattr(
        job_safety,
        "ensure_job_clearance",
        clearance,
    )

    duplicate_screening = Mock(
        side_effect=AssertionError("Duplicate AI screening")
    )

    monkeypatch.setattr(
        spec_safety_adapter,
        "ensure_manual_spec_safe",
        duplicate_screening,
    )

    evaluator = AsyncMock(
        return_value={
            "report": {},
            "comparison": {"status": "baseline_retained"},
        }
    )

    monkeypatch.setattr(
        optimization_worker,
        "evaluate_candidate",
        evaluator,
    )

    compiler = Mock()
    compiler.compile.return_value = {"instructions.md": "test"}

    context = {
        "evaluation": SimpleNamespace(
            live=False,
            report_data={},
        ),
        "config": {},
        "original": object(),
        "plan": object(),
        "benchmark": object(),
        "compiler_class": lambda: compiler,
        "platform_schema": SimpleNamespace(
            instruction_file="instructions.md"
        ),
    }

    db = Mock()

    results = asyncio.run(
        optimization_worker.process_optimization_candidates(
            db,
            context,
        )
    )

    clearance.assert_called_once_with(
        db,
        candidate["spec_data"],
        [],
    )

    duplicate_screening.assert_not_called()
    evaluator.assert_awaited_once()
    assert results[0]["safety"] == candidate["safety"]

def test_evaluation_budget_exhaustion_skips_comparison(monkeypatch):
    from dataclasses import dataclass
    from unittest.mock import Mock

    from backend.app import optimization_worker
    from backend.app.pipeline import evaluation_adapter, optimization_adapter

    @dataclass
    class Report:
        metrics: dict

    report = Report(metrics={"errors": {"budget_exceeded": 1}})

    monkeypatch.setattr(
        evaluation_adapter,
        "run_benchmark",
        AsyncMock(return_value=(report, None)),
    )

    comparison = Mock()
    monkeypatch.setattr(
        optimization_adapter,
        "compare_evaluation_reports",
        comparison,
    )

    result = asyncio.run(
        optimization_worker.evaluate_candidate(
            object(),
            "test instructions",
            {},
        )
    )

    assert result["comparison"] is None
    assert result["report"]["metrics"]["errors"]["budget_exceeded"] == 1
    comparison.assert_not_called()


@pytest.mark.parametrize(
    "expected_code",
    [
        "candidate_validation_failed",
        "invalid_model_output",
        "provider_unavailable",
        "comparison_failed",
    ],
)
def test_candidate_error_classification(monkeypatch, expected_code):
    from backend.app.pipeline import optimization_adapter

    error_types = {
        code: type(code, (Exception,), {})
        for code in (
            "candidate_validation_failed",
            "invalid_model_output",
            "provider_unavailable",
            "comparison_failed",
        )
    }

    monkeypatch.setattr(
        optimization_adapter,
        "candidate_processing_exceptions",
        lambda: {
            code: (error_type,)
            for code, error_type in error_types.items()
        },
    )

    error = error_types[expected_code]()

    assert optimization_adapter.candidate_rejection_code(
        error
    ) == expected_code


def test_unexpected_candidate_error_is_not_classified(monkeypatch):
    from backend.app.pipeline import optimization_adapter

    monkeypatch.setattr(
        optimization_adapter,
        "candidate_processing_exceptions",
        lambda: {},
    )

    assert optimization_adapter.candidate_rejection_code(
        RuntimeError("Unexpected failure")
    ) is None


@pytest.mark.parametrize(
    "blocked_first",
    [False, True],
)
def test_candidate_releases_moderation_lock(
    monkeypatch,
    blocked_first,
):
    from unittest.mock import Mock

    from fastapi import HTTPException
    from sqlalchemy import text

    from backend.app import optimization_worker
    from backend.app.db.session import SessionLocal
    from backend.app.services import job_safety
    from backend.app.services.moderation_blocklist import (
        lock_moderation_transaction,
    )

    candidates = [
        {
            "priority_rank": rank,
            "area": "test",
            "status": "accepted",
            "spec_data": {"rank": rank},
            "safety": {
                "verdict": "allow",
                "conditions": [],
            },
            "generation_usage": {"cost_usd": 0.0},
        }
        for rank in (1, 2)
    ]

    monkeypatch.setattr(
        optimization_worker,
        "generate_candidates",
        AsyncMock(return_value=candidates),
    )

    def clearance(db, spec_data, conditions):
        lock_moderation_transaction(db)

        if blocked_first and spec_data["rank"] == 1:
            raise HTTPException(
                status_code=409,
                detail="Skill content is under administrative moderation",
            )

    monkeypatch.setattr(
        job_safety,
        "ensure_job_clearance",
        clearance,
    )

    def assert_lock_released():
        with SessionLocal() as observer:
            try:
                acquired = observer.execute(
                    text("SELECT pg_try_advisory_xact_lock(:key)"),
                    {"key": 140014},
                ).scalar_one()

                assert acquired is True
            finally:
                observer.rollback()

    async def evaluate(*args, **kwargs):
        assert_lock_released()

        return {
            "report": {"metrics": {"errors": {}}},
            "comparison": {"status": "baseline_retained"},
        }

    evaluator = AsyncMock(side_effect=evaluate)

    monkeypatch.setattr(
        optimization_worker,
        "evaluate_candidate",
        evaluator,
    )

    compiler = Mock()
    compiler.compile.return_value = {
        "instructions.md": "test"
    }

    context = {
        "evaluation": SimpleNamespace(
            live=False,
            report_data={},
        ),
        "config": {},
        "original": object(),
        "plan": object(),
        "benchmark": object(),
        "compiler_class": lambda: compiler,
        "platform_schema": SimpleNamespace(
            instruction_file="instructions.md",
        ),
    }

    with SessionLocal() as db:
        results = asyncio.run(
            optimization_worker.process_optimization_candidates(
                db,
                context,
            )
        )

        assert_lock_released()

    assert len(results) == 2
    assert results[1]["status"] == "accepted"

    if blocked_first:
        assert results[0]["status"] == "rejected"
        assert results[0]["rejection_code"] == "blocklist_rejected"
        assert evaluator.await_count == 1
    else:
        assert results[0]["status"] == "accepted"
        assert evaluator.await_count == 2


def test_baseline_releases_moderation_lock(monkeypatch):
    from unittest.mock import Mock
    from uuid import uuid4

    from sqlalchemy import text

    from backend.app.db.session import SessionLocal
    from backend.app.optimization_worker import load_optimization_baseline
    from backend.app.services import job_safety
    from backend.app.services.moderation_blocklist import (
        lock_moderation_transaction,
    )

    spec = SimpleNamespace(
        id=uuid4(),
        spec_data={},
    )

    evaluation = SimpleNamespace(
        id=uuid4(),
        spec_version_id=spec.id,
        status="completed",
        instructions_hash="test-hash",
        report_data={
            "status": "completed",
            "instructions_hash": "test-hash",
        },
        task_id=uuid4(),
        safety_conditions=[],
        screening_usage={"cost_usd": 0.0},
    )

    task = SimpleNamespace(id=evaluation.task_id)

    run = SimpleNamespace(
        spec_version_id=spec.id,
        evaluation_run_id=evaluation.id,
    )

    def safety_check(db, *args):
        lock_moderation_transaction(db)

    monkeypatch.setattr(
        job_safety,
        "ensure_job_safe",
        safety_check,
    )

    with SessionLocal() as db:
        monkeypatch.setattr(
            db,
            "get",
            Mock(side_effect=[spec, evaluation, task]),
        )

        result = load_optimization_baseline(db, run)

        assert result == (spec, evaluation, task)

        with SessionLocal() as observer:
            try:
                acquired = observer.execute(
                    text("SELECT pg_try_advisory_xact_lock(:key)"),
                    {"key": 140014},
                ).scalar_one()

                assert acquired is True
            finally:
                observer.rollback()


@pytest.mark.parametrize(
    "code",
    [
        "candidate_validation_failed",
        "invalid_model_output",
        "provider_unavailable",
    ],
)
def test_generation_error_preserves_next_candidate(monkeypatch, code):
    from backend.app import optimization_worker
    from backend.app.pipeline import optimization_adapter

    mock_candidate_ai_dependencies(monkeypatch)

    class CandidateError(Exception):
        pass

    monkeypatch.setattr(
        optimization_adapter,
        "candidate_processing_exceptions",
        lambda: {code: (CandidateError,)},
    )

    evidence = {
        "spec_data": {"skill": "test"},
        "safety": {"verdict": "allow", "conditions": []},
        "generation_usage": {"cost_usd": 0.0},
    }

    generator = AsyncMock(
        side_effect=[CandidateError(), evidence],
    )

    monkeypatch.setattr(
        optimization_adapter,
        "generate_candidate_with_evidence",
        generator,
    )

    plan = SimpleNamespace(
        work_items=[make_item(1), make_item(2)],
    )

    results = asyncio.run(
        optimization_worker.generate_candidates({}, plan)
    )

    assert len(results) == 2
    assert results[0]["status"] == "rejected"
    assert results[0]["rejection_code"] == code
    assert results[1]["status"] == "accepted"
    assert generator.await_count == 2


@pytest.mark.parametrize(
    "code",
    ["comparison_failed", "provider_unavailable"],
)
def test_evaluation_error_preserves_next_candidate(monkeypatch, code):
    from unittest.mock import Mock

    from backend.app import optimization_worker
    from backend.app.pipeline import optimization_adapter
    from backend.app.services import job_safety

    mock_candidate_ai_dependencies(monkeypatch)

    class CandidateError(Exception):
        pass

    monkeypatch.setattr(
        optimization_adapter,
        "candidate_processing_exceptions",
        lambda: {code: (CandidateError,)},
    )

    candidates = [
        {
            "priority_rank": rank,
            "area": "test",
            "status": "accepted",
            "spec_data": {"rank": rank},
            "safety": {"verdict": "allow", "conditions": []},
            "generation_usage": {"cost_usd": 0.0},
        }
        for rank in (1, 2)
    ]

    monkeypatch.setattr(
        optimization_worker,
        "generate_candidates",
        AsyncMock(return_value=candidates),
    )

    monkeypatch.setattr(
        job_safety,
        "ensure_job_clearance",
        Mock(),
    )

    evaluator = AsyncMock(
        side_effect=[
            CandidateError(),
            {
                "report": {"metrics": {"errors": {}}},
                "comparison": {"status": "baseline_retained"},
            },
        ],
    )

    monkeypatch.setattr(
        optimization_worker,
        "evaluate_candidate",
        evaluator,
    )

    compiler = Mock()
    compiler.compile.return_value = {"instructions.md": "test"}

    context = {
        "evaluation": SimpleNamespace(live=False, report_data={}),
        "config": {},
        "original": object(),
        "plan": object(),
        "benchmark": object(),
        "compiler_class": lambda: compiler,
        "platform_schema": SimpleNamespace(
            instruction_file="instructions.md",
        ),
    }

    results = asyncio.run(
        optimization_worker.process_optimization_candidates(
            Mock(),
            context,
        )
    )

    assert len(results) == 2
    assert results[0]["status"] == "rejected"
    assert results[0]["rejection_code"] == code
    assert results[1]["status"] == "accepted"
    assert evaluator.await_count == 2
