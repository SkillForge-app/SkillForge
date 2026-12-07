from backend.tests.database_guard import is_safe_test_database

import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.db.models import DesignRun, Project
from backend.app.services import queue_failure


@pytest.fixture
def db(monkeypatch):
    database_url = os.getenv("DATABASE_URL", "")

    if not is_safe_test_database(database_url):
        pytest.skip("A dedicated test database is required")

    engine = create_engine(database_url)
    connection = engine.connect()
    transaction = connection.begin()

    def session_factory():
        return Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )

    session = session_factory()

    monkeypatch.setattr(
        queue_failure,
        "SessionLocal",
        session_factory,
    )

    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()
        engine.dispose()


@pytest.mark.parametrize(
    "matching_identity",
    [True, False],
)
def test_failure_callback_database_integration(
    db,
    matching_identity,
):
    project = Project(
        name=f"BE06 Test {uuid4()}",
    )

    db.add(project)
    db.flush()

    job_id = str(uuid4())

    run = DesignRun(
        project_id=project.id,
        request_text="Create a Python assistant",
        selected_targets=["claude"],
        status="running",
        queue_job_id=job_id,
        progress=[],
        issues=[],
        usage={},
    )

    db.add(run)
    db.commit()

    run_id = run.id

    job = SimpleNamespace(
        id=job_id if matching_identity else str(uuid4()),
        args=(str(run_id),),
        func_name=(
            "backend.app.services.design_runs.execute_start_job"
        ),
    )

    queue_failure.handle_queue_failure(
        job,
        None,
        TimeoutError,
        TimeoutError("Integration test timeout"),
        None,
    )

    db.expire_all()

    updated_run = db.get(DesignRun, run_id)

    assert updated_run is not None

    if matching_identity:
        assert updated_run.status == "failed"
        assert updated_run.error_code == "job_timeout"
        assert updated_run.completed_at is not None
    else:
        assert updated_run.status == "running"
        assert updated_run.error_code is None
        assert updated_run.completed_at is None