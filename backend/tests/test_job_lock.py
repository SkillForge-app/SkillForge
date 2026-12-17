from backend.tests.database_guard import is_safe_test_database

import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine

from backend.app.services.job_lock import (
    acquire_job_lock,
    get_job_lock_key,
)


@pytest.fixture
def lock_engine():
    database_url = os.environ.get("DATABASE_URL", "")

    if not is_safe_test_database(database_url):
        pytest.skip("Job lock tests require skillforge_test database")

    engine = create_engine(
        database_url,
        pool_pre_ping=True,
    )

    try:
        yield engine

    finally:
        engine.dispose()


def test_job_lock_key_is_deterministic():
    job_id = uuid4()

    assert get_job_lock_key(job_id) == get_job_lock_key(job_id)


def test_job_lock_key_is_valid_bigint():
    key = get_job_lock_key(uuid4())

    assert -(2**63) <= key <= (2**63 - 1)


def test_job_lock_prevents_duplicate_execution(lock_engine):
    job_id = uuid4()

    with acquire_job_lock(lock_engine, job_id) as first_lock:
        assert first_lock is True

        with acquire_job_lock(lock_engine, job_id) as second_lock:
            assert second_lock is False


def test_job_lock_is_released_after_execution(lock_engine):
    job_id = uuid4()

    with acquire_job_lock(lock_engine, job_id) as acquired:
        assert acquired is True

    with acquire_job_lock(lock_engine, job_id) as acquired:
        assert acquired is True


def test_different_jobs_can_execute_concurrently(lock_engine):
    first_job = uuid4()
    second_job = uuid4()

    with acquire_job_lock(lock_engine, first_job) as first_lock:
        assert first_lock is True

        with acquire_job_lock(lock_engine, second_job) as second_lock:
            assert second_lock is True


def test_job_lock_is_released_after_exception(lock_engine):
    job_id = uuid4()

    with pytest.raises(RuntimeError, match="Execution failed"):
        with acquire_job_lock(lock_engine, job_id) as acquired:
            assert acquired is True

            raise RuntimeError("Execution failed")

    with acquire_job_lock(lock_engine, job_id) as acquired:
        assert acquired is True