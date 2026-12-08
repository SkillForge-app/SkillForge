from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from backend.app.api.routes import benchmark
from backend.app.core.config import settings
from backend.app.schemas.benchmark import BenchmarkRunCreate


@pytest.fixture
def benchmark_setup(monkeypatch):
    task_id = uuid4()
    spec_id = uuid4()

    payload = BenchmarkRunCreate(
        task_id=task_id,
        spec_version_id=spec_id,
        platform="claude_code",
    )

    db = MagicMock()

    db.get.side_effect = [
        SimpleNamespace(
            id=task_id,
            config={},
            dataset_version="1.0.0",
        ),
        SimpleNamespace(id=spec_id, spec_data={"skill": {"name": "test-skill"}}),
    ]

    def refresh(run):
        run.id = uuid4()

    db.refresh.side_effect = refresh

    enqueue = MagicMock()

    monkeypatch.setattr(
        benchmark.skills_queue,
        "enqueue",
        enqueue,
    )

    return payload, db, enqueue


def test_benchmark_enqueue_uses_configured_timeout(
    benchmark_setup, monkeypatch
):
    payload, db, enqueue = benchmark_setup

    monkeypatch.setattr(
        settings,
        "BENCHMARK_JOB_TIMEOUT_SECONDS",
        2400,
    )

    run = benchmark.create_benchmark_run(
        payload,
        db,
        user=be13_test_admin(),
        _admin=be13_test_admin(),
    )

    assert run.status == "queued"

    enqueue.assert_called_once_with(
        "backend.app.benchmark_worker.run_benchmark_job",
        str(run.id),
        job_timeout=2400,
        on_failure=benchmark.handle_queue_failure,
        meta={"trace_context": benchmark.capture_trace_context()},
    )


def test_benchmark_queue_error_does_not_expose_details(
    benchmark_setup
):
    payload, db, enqueue = benchmark_setup

    private_error = "PRIVATE_REDIS_ERROR_TEST"

    enqueue.side_effect = ConnectionError(private_error)

    with pytest.raises(HTTPException) as caught:
        benchmark.create_benchmark_run(
        payload,
        db,
        user=be13_test_admin(),
        _admin=be13_test_admin(),
    )

    assert caught.value.status_code == 503

    assert caught.value.detail == (
        "Benchmark worker queue is unavailable."
    )

    run = db.add.call_args.args[0]

    assert run.status == "failed"
    assert run.completed_at is not None
    assert run.error_message.startswith("queue_unavailable:")
    assert private_error not in run.error_message
    assert private_error not in str(caught.value.detail)
    assert db.commit.call_count == 2


import pytest  # noqa: E402 - Import after database safety guard


@pytest.fixture(autouse=True)
def be13_mock_quota(monkeypatch):
    monkeypatch.setattr(
        benchmark,
        "enforce_user_quota",
        lambda user_id: None,
    )


def be13_test_admin():
    from uuid import uuid4

    return SimpleNamespace(
        id=uuid4(),
        role="admin",
        is_active=True,
    )


@pytest.fixture(autouse=True)
def be14_mock_benchmark_safety(monkeypatch):
    monkeypatch.setattr(
        benchmark,
        "ensure_spec_not_blocked",
        MagicMock(),
    )
    monkeypatch.setattr(
        benchmark,
        "lock_moderation_transaction",
        MagicMock(),
    )
    monkeypatch.setattr(
        benchmark,
        "ensure_manual_spec_safe",
        MagicMock(return_value={
            "conditions": [],
            "usage": {"cost_usd": 0.0, "calls": 0},
        }),
    )
