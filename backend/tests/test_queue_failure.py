from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from backend.app.services import queue_failure


@pytest.mark.parametrize(
    "function_name,model_name",
    [
        (
            "backend.app.services.design_runs.execute_start_job",
            "design",
        ),
        (
            "backend.app.services.design_runs.execute_answers_job",
            "design",
        ),
        (
            "backend.app.benchmark_worker.run_benchmark_job",
            "benchmark",
        ),
    ],
)
@pytest.mark.parametrize(
    "error_type",
    [TimeoutError, RuntimeError],
)
def test_queue_failure_updates_run(
    monkeypatch,
    function_name,
    model_name,
    error_type,
):
    run_id = uuid4()
    job_id = str(uuid4())

    run = SimpleNamespace(
        id=run_id,
        queue_job_id=job_id,
        status="running",
        error_code=None,
        error_message=None,
        user_message=None,
        updated_at=None,
        completed_at=None,
    )

    db = MagicMock()

    db.query.return_value.filter.return_value \
        .with_for_update.return_value.first.return_value = run

    monkeypatch.setattr(
        queue_failure,
        "SessionLocal",
        lambda: db,
    )

    job = SimpleNamespace(
        id=job_id,
        args=(str(run_id),),
        func_name=function_name,
    )

    queue_failure.handle_queue_failure(
        job,
        None,
        error_type,
        error_type("Test failure"),
        None,
    )

    assert run.status == "failed"
    assert run.completed_at is not None

    if model_name == "design":
        assert run.error_code == (
            "job_timeout"
            if error_type is TimeoutError
            else "worker_failure"
        )

        assert run.user_message
        assert run.updated_at is not None

    else:
        assert run.error_message

    db.commit.assert_called_once()
    db.close.assert_called_once()


@pytest.mark.parametrize(
    "run_status",
    [
        "completed",
        "failed",
        "needs_input",
        "blocked",
        "retry_later",
    ],
)
def test_failure_handler_preserves_existing_state(
    monkeypatch,
    run_status,
):
    job_id = str(uuid4())

    run = SimpleNamespace(
        id=uuid4(),
        queue_job_id=job_id,
        status=run_status,
        completed_at=None,
    )

    db = MagicMock()

    db.query.return_value.filter.return_value \
        .with_for_update.return_value.first.return_value = run

    monkeypatch.setattr(
        queue_failure,
        "SessionLocal",
        lambda: db,
    )

    job = SimpleNamespace(
        id=job_id,
        args=(str(run.id),),
        func_name=(
            "backend.app.services.design_runs.execute_start_job"
        ),
    )

    queue_failure.handle_queue_failure(
        job,
        None,
        TimeoutError,
        TimeoutError("Test timeout"),
        None,
    )

    assert run.status == run_status

    db.commit.assert_not_called()
    db.close.assert_called_once()


@pytest.mark.parametrize(
    "function_name",
    [
        "backend.app.services.design_runs.execute_start_job",
        "backend.app.services.design_runs.execute_answers_job",
    ],
)
@pytest.mark.parametrize(
    "run_status",
    ["queued", "running"],
)
def test_stale_callback_is_ignored(
    monkeypatch,
    function_name,
    run_status,
):
    run = SimpleNamespace(
        id=uuid4(),
        status=run_status,
        queue_job_id=str(uuid4()),
        error_code=None,
        completed_at=None,
    )

    db = MagicMock()

    db.query.return_value.filter.return_value \
        .with_for_update.return_value.first.return_value = run

    monkeypatch.setattr(
        queue_failure,
        "SessionLocal",
        lambda: db,
    )

    old_job = SimpleNamespace(
        id=str(uuid4()),
        args=(str(run.id),),
        func_name=function_name,
    )

    queue_failure.handle_queue_failure(
        old_job,
        None,
        TimeoutError,
        TimeoutError("Old execution timed out"),
        None,
    )

    assert run.status == run_status
    assert run.error_code is None
    assert run.completed_at is None

    db.commit.assert_not_called()
    db.close.assert_called_once()