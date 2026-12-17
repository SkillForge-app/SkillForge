from backend.tests.database_guard import is_safe_test_database

import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


@pytest.fixture
def recovery_db(monkeypatch):
    database_url = os.environ.get("DATABASE_URL", "")

    if not is_safe_test_database(database_url):
        pytest.skip("Recovery tests require skillforge_test database")

    from backend.app import worker
    from backend.app.services import job_recovery

    engine = create_engine(
        database_url,
        pool_pre_ping=True,
    )

    connection = engine.connect()
    transaction = connection.begin()

    def session_factory():
        return Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
        )

    monkeypatch.setattr(worker, "SessionLocal", session_factory)
    monkeypatch.setattr(job_recovery, "SessionLocal", session_factory)
    monkeypatch.setattr(worker, "engine", engine)

    db = session_factory()

    try:
        yield db, engine

    finally:
        db.close()
        transaction.rollback()
        connection.close()
        engine.dispose()


@pytest.fixture(autouse=True)
def recovery_settings(monkeypatch):
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "JOB_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(settings, "JOB_TIMEOUT_SECONDS", 300)
    monkeypatch.setattr(settings, "JOB_RETRY_DELAY_SECONDS", 10)
    monkeypatch.setattr(settings, "JOB_RETRY_MAX_DELAY_SECONDS", 30)


def create_running_job(db, attempts=1, age_seconds=600):
    from backend.app.db.models import (
        Project,
        SpecVersion,
        Compilation,
        Job,
    )

    project = Project(
        name=f"Recovery Test {uuid4()}",
    )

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
        status="running",
    )

    db.add(compilation)
    db.flush()

    job = Job(
        compilation_id=compilation.id,
        job_type="compiler_run",
        status="running",
        attempts=attempts,
        started_at=(
            datetime.now(timezone.utc)
            - timedelta(seconds=age_seconds)
        ),
    )

    db.add(job)
    db.commit()

    return job.id, compilation.id


def test_expired_job_is_recovered(recovery_db):
    from backend.app.db.models import Job, Compilation
    from backend.app.services.job_recovery import recover_stuck_jobs

    db, _ = recovery_db

    job_id, compilation_id = create_running_job(db)

    assert recover_stuck_jobs() == 1

    db.expire_all()

    job = db.get(Job, job_id)
    compilation = db.get(Compilation, compilation_id)

    assert job.status == "queued"
    assert job.attempts == 1
    assert job.next_attempt_at is not None
    assert job.completed_at is None
    assert "expired" in job.error_message.lower()

    assert compilation.status == "pending"


def test_expired_job_with_exhausted_attempts_fails(recovery_db):
    from backend.app.db.models import Job, Compilation
    from backend.app.services.job_recovery import recover_stuck_jobs

    db, _ = recovery_db

    job_id, compilation_id = create_running_job(
        db,
        attempts=3,
    )

    assert recover_stuck_jobs() == 1

    db.expire_all()

    job = db.get(Job, job_id)
    compilation = db.get(Compilation, compilation_id)

    assert job.status == "failed"
    assert job.attempts == 3
    assert job.next_attempt_at is None
    assert job.completed_at is not None
    assert "expired" in job.error_message.lower()

    assert compilation.status == "failed"


def test_recent_running_job_is_not_recovered(recovery_db):
    from backend.app.db.models import Job
    from backend.app.services.job_recovery import recover_stuck_jobs

    db, _ = recovery_db

    job_id, _ = create_running_job(
        db,
        age_seconds=10,
    )

    assert recover_stuck_jobs() == 0

    db.expire_all()

    job = db.get(Job, job_id)

    assert job.status == "running"
    assert job.attempts == 1


def test_locked_job_is_not_recovered(recovery_db):
    from backend.app.db.models import Job
    from backend.app.services.job_lock import acquire_job_lock
    from backend.app.services.job_recovery import recover_stuck_jobs

    db, engine = recovery_db

    job_id, _ = create_running_job(db)

    with acquire_job_lock(engine, job_id) as acquired:
        assert acquired is True
        assert recover_stuck_jobs() == 0

        db.expire_all()

        job = db.get(Job, job_id)

        assert job.status == "running"

    assert recover_stuck_jobs() == 1

    db.expire_all()

    job = db.get(Job, job_id)

    assert job.status == "queued"


def test_recovered_job_is_not_recovered_twice(recovery_db):
    from backend.app.services.job_recovery import recover_stuck_jobs

    db, _ = recovery_db

    create_running_job(db)

    assert recover_stuck_jobs() == 1
    assert recover_stuck_jobs() == 0