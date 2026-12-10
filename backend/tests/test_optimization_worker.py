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


def test_generate_candidates_respects_limit(monkeypatch):
    candidate = SimpleNamespace(
        model_dump=lambda **kwargs: {"skill": "test"}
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
        return_value={"status": "raw_metrics_only"}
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
    assert result["comparison"]["status"] == "raw_metrics_only"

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
        AsyncMock(return_value=[{"priority_rank": 1}]),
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

    run = create_optimization(payload, db, admin=admin)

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
        create_optimization(payload, db, admin=admin)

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
        create_optimization(payload, db, admin=admin)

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
