from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from backend.app.api.routes import benchmark
from backend.app.db.models import (
    EvaluationExperiment,
    EvaluationRun,
    EvaluationTask,
    Repository,
    SpecVersion,
)


@pytest.fixture
def payload():
    return SimpleNamespace(
        task_id=uuid4(),
        spec_version_id=uuid4(),
        repository_id=None,
        experiment_id=None,
        platform="claude",
        split="test",
        live=False,
        config={},
    )


@pytest.fixture
def database():
    return Mock()


def configure_database(database, records):
    database.get.side_effect = (
        lambda model, identifier: records.get(model)
    )


@pytest.mark.parametrize(
    "missing_model,expected_detail",
    [
        (EvaluationTask, "Benchmark task not found."),
        (SpecVersion, "Spec version not found."),
        (Repository, "Repository not found."),
        (EvaluationExperiment, "Experiment not found."),
    ],
)
def test_missing_benchmark_reference(
    payload,
    database,
    missing_model,
    expected_detail,
):
    project_id = uuid4()

    payload.repository_id = uuid4()
    payload.experiment_id = uuid4()

    records = {
        EvaluationTask: SimpleNamespace(id=payload.task_id),
        SpecVersion: SimpleNamespace(project_id=project_id),
        Repository: SimpleNamespace(project_id=project_id),
        EvaluationExperiment: SimpleNamespace(
            id=payload.experiment_id
        ),
    }

    records[missing_model] = None

    configure_database(database, records)

    with pytest.raises(HTTPException) as error:
        benchmark.create_benchmark_run(
        payload,
        database,
        user=be13_test_admin(),
        _admin=be13_test_admin(),
    )

    assert error.value.status_code == 404
    assert error.value.detail == expected_detail

    database.add.assert_not_called()
    database.commit.assert_not_called()


def test_repository_project_mismatch(payload, database):
    payload.repository_id = uuid4()

    configure_database(
        database,
        {
            EvaluationTask: Mock(),
            SpecVersion: SimpleNamespace(project_id=uuid4()),
            Repository: SimpleNamespace(project_id=uuid4()),
        },
    )

    with pytest.raises(HTTPException) as error:
        benchmark.create_benchmark_run(
        payload,
        database,
        user=be13_test_admin(),
        _admin=be13_test_admin(),
    )

    assert error.value.status_code == 422
    assert error.value.detail == (
        "Repository must belong to the same project "
        "as the spec version."
    )

    database.add.assert_not_called()
    database.commit.assert_not_called()


def test_benchmark_queue_failure(
    payload, database, monkeypatch
):
    configure_database(
        database,
        {
            EvaluationTask: Mock(
                config={},
                dataset_version="1.0.0",
            ),
            SpecVersion: Mock(spec_data={"skill": {"name": "test-skill"}}),
        },
    )

    enqueue = Mock(
        side_effect=ConnectionError(
            "redis://internal-host:6379/0 "
            "sensitive-test-marker"
        )
    )

    monkeypatch.setattr(
        benchmark.skills_queue,
        "enqueue",
        enqueue,
    )

    with pytest.raises(HTTPException) as error:
        benchmark.create_benchmark_run(
        payload,
        database,
        user=be13_test_admin(),
        _admin=be13_test_admin(),
    )

    assert error.value.status_code == 503
    assert error.value.detail == (
        "Benchmark worker queue is unavailable."
    )

    database.add.assert_called_once()

    run = database.add.call_args.args[0]

    assert isinstance(run, EvaluationRun)
    assert run.status == "failed"
    assert run.error_message == (
        "queue_unavailable: Benchmark worker queue is unavailable."
    )
    assert run.completed_at is not None
    assert "internal-host" not in run.error_message
    assert "sensitive-test-marker" not in run.error_message
    assert "sensitive-test-marker" not in error.value.detail
    assert database.commit.call_count == 2

    enqueue.assert_called_once()


def test_missing_benchmark_run(database):
    database.get.return_value = None

    run_id = str(uuid4())

    with pytest.raises(HTTPException) as error:
        benchmark.get_benchmark_run(run_id, database)

    assert error.value.status_code == 404
    assert error.value.detail == "Benchmark run not found."

    database.get.assert_called_once_with(
        EvaluationRun,
        run_id,
    )


def test_existing_benchmark_run(database):
    run_id = str(uuid4())

    run = Mock(spec=EvaluationRun)
    database.get.return_value = run

    result = benchmark.get_benchmark_run(
        run_id,
        database,
    )

    assert result is run

    database.get.assert_called_once_with(
        EvaluationRun,
        run_id,
    )


import pytest  # noqa: E402 - Import after database safety guard


@pytest.fixture(autouse=True)
def be13_mock_quota(monkeypatch):
    monkeypatch.setattr(
        benchmark,
        "enforce_user_quota",
        lambda user_id: None,
    )


def be13_test_admin():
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
        Mock(),
    )
    monkeypatch.setattr(
        benchmark,
        "lock_moderation_transaction",
        Mock(),
    )
    monkeypatch.setattr(
        benchmark,
        "ensure_manual_spec_safe",
        Mock(return_value={
            "conditions": [],
            "usage": {"cost_usd": 0.0, "calls": 0},
        }),
    )
