from backend.tests.database_guard import is_safe_test_database

import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

DATABASE_URL = os.environ.get("DATABASE_URL", "")

if not is_safe_test_database(DATABASE_URL):
    pytest.skip(
        "Tests require DATABASE_URL pointing to skillforge_test",
        allow_module_level=True,
    )

from backend.app.db.models import Project, SpecVersion, Compilation, Job  # noqa: E402 - Import after database safety guard
from backend.app.services.job_service import claim_next_job  # noqa: E402 - Import after database safety guard


engine = create_engine(DATABASE_URL, pool_pre_ping=True)


@pytest.fixture
def db():
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def create_queued_job(db):
    project = Project(name="Job Service Test")
    db.add(project)
    db.flush()

    spec_version = SpecVersion(
        project_id=project.id,
        version_number=1,
        spec_data={},
    )
    db.add(spec_version)
    db.flush()

    compilation = Compilation(
        project_id=project.id,
        spec_version_id=spec_version.id,
        target_platform="claude_code",
        status="pending",
    )
    db.add(compilation)
    db.flush()

    job = Job(
        compilation_id=compilation.id,
        job_type="compiler_run",
        status="queued",
        attempts=0,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    return job.id, compilation.id


def test_claim_next_job_updates_job_and_compilation(db):
    job_id, compilation_id = create_queued_job(db)

    job = claim_next_job(db)

    assert job is not None
    assert job.id == job_id
    assert job.status == "running"
    assert job.attempts == 1
    assert job.started_at is not None

    compilation = db.get(Compilation, compilation_id)

    assert compilation.status == "running"


def test_claim_next_job_returns_none_when_queue_is_empty(db):
    job = claim_next_job(db)

    assert job is None


def test_running_job_is_not_claimed_again(db):
    job_id, _ = create_queued_job(db)

    first_claim = claim_next_job(db)
    second_claim = claim_next_job(db)

    assert first_claim.id == job_id
    assert second_claim is None
def test_future_retry_is_not_claimed(db):
    from datetime import datetime, timedelta, timezone

    job_id, _ = create_queued_job(db)

    job = db.get(Job, job_id)

    job.next_attempt_at = (
        datetime.now(timezone.utc) + timedelta(minutes=5)
    )

    db.commit()

    assert claim_next_job(db) is None
    assert job.status == "queued"
    assert job.attempts == 0


def test_due_retry_is_claimed(db):
    from datetime import datetime, timedelta, timezone

    job_id, _ = create_queued_job(db)

    job = db.get(Job, job_id)
    job.attempts = 1

    job.next_attempt_at = (
        datetime.now(timezone.utc) - timedelta(seconds=1)
    )

    db.commit()

    claimed = claim_next_job(db)

    assert claimed is not None
    assert claimed.id == job_id
    assert claimed.status == "running"
    assert claimed.attempts == 2
    assert claimed.next_attempt_at is None


def test_exhausted_job_is_marked_failed(db, monkeypatch):
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "JOB_MAX_ATTEMPTS", 3)

    job_id, compilation_id = create_queued_job(db)

    job = db.get(Job, job_id)
    job.attempts = 3
    job.error_message = "Previous temporary failure"

    db.commit()

    assert claim_next_job(db) is None

    compilation = db.get(Compilation, compilation_id)

    assert job.status == "failed"
    assert compilation.status == "failed"
    assert job.attempts == 3
    assert job.completed_at is not None
    assert job.next_attempt_at is None
    assert job.error_message == "Previous temporary failure"