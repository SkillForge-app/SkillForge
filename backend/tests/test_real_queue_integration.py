from backend.tests.database_guard import is_safe_test_database

import os
import time
from uuid import uuid4

import pytest
from rq import Queue, SimpleWorker, Worker
from rq.job import JobStatus

from backend.app.db.models import DesignRun, Project
from backend.app.db.session import SessionLocal
from backend.app.queues import redis_connection
from backend.app.services import design_runs
from backend.app.services.queue_failure import handle_queue_failure


def slow_pipeline():
    time.sleep(5)
    raise AssertionError("Pipeline should have timed out")


def test_real_worker_timeout_persists_failure(monkeypatch):
    if os.getenv("BE06_REDIS_INTEGRATION") != "1":
        pytest.skip("Redis integration test is not enabled")

    if not is_safe_test_database(os.getenv("DATABASE_URL", "")):
        pytest.fail("A dedicated test database is required")

    assert redis_connection.ping()

    queue = Queue(
        f"be06-integration-{uuid4().hex}",
        connection=redis_connection,
    )

    db = SessionLocal()
    project_id = None
    run_id = None
    job = None

    try:
        project = Project(name=f"BE06 Integration {uuid4()}")
        db.add(project)
        db.commit()
        project_id = project.id

        run = design_runs.create_run(
            db,
            project_id,
            "Create a Python assistant",
            ["claude"],
        )

        run_id = run.id

        monkeypatch.setattr(
            design_runs,
            "get_pipeline",
            slow_pipeline,
        )

        job = queue.enqueue(
            "backend.app.services.design_runs.execute_start_job",
            str(run_id),
            job_id=run.queue_job_id,
            job_timeout=1,
            on_failure=handle_queue_failure,
            result_ttl=60,
            failure_ttl=60,
        )

        worker_class = SimpleWorker if os.name == "nt" else Worker

        worker = worker_class(
            [queue],
            connection=redis_connection,
        )

        worker.work(burst=True)

        job.refresh()
        db.expire_all()

        updated_run = db.get(DesignRun, run_id)

        assert job.get_status() == JobStatus.FAILED
        assert "JobTimeoutException" in (job.exc_info or "")
        assert updated_run is not None
        assert updated_run.status == "failed"
        assert updated_run.error_code == "job_timeout"
        assert updated_run.completed_at is not None

    finally:
        db.rollback()

        if job is not None:
            job.delete()

        queue.delete()

        if run_id is not None:
            db.query(DesignRun).filter(
                DesignRun.id == run_id
            ).delete()

        if project_id is not None:
            db.query(Project).filter(
                Project.id == project_id
            ).delete()

        db.commit()
        db.close()


def test_real_worker_exhausts_initialization_retries(monkeypatch):
    from backend.app.core.config import settings

    if os.getenv("BE06_REDIS_INTEGRATION") != "1":
        pytest.skip("Redis integration test is not enabled")

    if not is_safe_test_database(os.getenv("DATABASE_URL", "")):
        pytest.fail("A dedicated test database is required")

    assert redis_connection.ping()

    queue = Queue(
        f"be06-retry-integration-{uuid4().hex}",
        connection=redis_connection,
    )

    attempts_key = f"be06-attempts:{uuid4().hex}"

    monkeypatch.setattr(settings, "JOB_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(settings, "JOB_RETRY_DELAY_SECONDS", 0)
    monkeypatch.setattr(settings, "JOB_RETRY_MAX_DELAY_SECONDS", 0)

    def failing_pipeline():
        redis_connection.incr(attempts_key)
        raise ConnectionError("Pipeline temporarily unavailable")

    monkeypatch.setattr(
        design_runs,
        "get_pipeline",
        failing_pipeline,
    )

    db = SessionLocal()
    project_id = None
    run_id = None
    job = None

    try:
        project = Project(name=f"BE06 Retry Test {uuid4()}")
        db.add(project)
        db.commit()

        project_id = project.id

        run = design_runs.create_run(
            db,
            project_id,
            "Create a Python assistant",
            ["claude"],
        )

        run_id = run.id

        job = queue.enqueue(
            "backend.app.services.design_runs.execute_start_job",
            str(run_id),
            job_id=run.queue_job_id,
            job_timeout=30,
            on_failure=handle_queue_failure,
            result_ttl=60,
            failure_ttl=60,
        )

        worker_class = SimpleWorker if os.name == "nt" else Worker

        worker = worker_class(
            [queue],
            connection=redis_connection,
        )

        worker.work(burst=True)

        db.expire_all()
        updated_run = db.get(DesignRun, run_id)

        assert redis_connection.get(attempts_key) == b"3"
        assert updated_run is not None
        assert updated_run.status == "failed"
        assert updated_run.error_code == "pipeline_initialization_failed"
        assert updated_run.user_message
        assert updated_run.completed_at is not None
        assert updated_run.spec_version_id is None

    finally:
        db.rollback()

        if job is not None:
            job.delete()

        queue.delete()
        redis_connection.delete(attempts_key)

        if run_id is not None:
            db.query(DesignRun).filter(
                DesignRun.id == run_id
            ).delete()

        if project_id is not None:
            db.query(Project).filter(
                Project.id == project_id
            ).delete()

        db.commit()
        db.close()


@pytest.mark.skipif(
    os.name == "nt",
    reason="Requires the Linux RQ signal-based timeout",
)
def test_answers_worker_timeout_while_waiting_for_lock(monkeypatch):
    from backend.app.db.session import engine
    from backend.app.services.job_lock import acquire_job_lock

    if os.getenv("BE06_REDIS_INTEGRATION") != "1":
        pytest.skip("Redis integration test is not enabled")

    assert is_safe_test_database(engine.url.render_as_string(hide_password=False))
    assert redis_connection.ping()

    queue = Queue(
        f"be07-lock-timeout-{uuid4().hex}",
        connection=redis_connection,
    )

    project_id = None
    run_id = None
    job = None

    try:
        with SessionLocal() as db:
            project = Project(name=f"BE07 Lock Timeout {uuid4()}")
            db.add(project)
            db.commit()
            project_id = project.id

            run = design_runs.create_run(
                db,
                project_id,
                "Create a Python assistant",
                ["claude"],
            )

            run_id = run.id
            run.status = "running"
            run.step = "analyze"
            queue_job_id = run.queue_job_id
            db.commit()

        def unexpected_pipeline():
            raise AssertionError("Pipeline must not start while locked")

        monkeypatch.setattr(
            design_runs,
            "get_pipeline",
            unexpected_pipeline,
        )

        job = queue.enqueue(
            "backend.app.services.design_runs.execute_answers_job",
            str(run_id),
            [],
            job_id=queue_job_id,
            job_timeout=2,
            on_failure=handle_queue_failure,
            result_ttl=60,
            failure_ttl=60,
        )

        with acquire_job_lock(engine, run_id) as acquired:
            assert acquired is True

            worker = SimpleWorker(
                [queue],
                connection=redis_connection,
            )

            worker.work(burst=True)

            job.refresh()

            assert job.get_status() == JobStatus.FAILED
            assert "JobTimeoutException" in (job.exc_info or "")

        with SessionLocal() as db:
            updated = db.get(DesignRun, run_id)

            assert updated is not None
            assert updated.status == "failed"
            assert updated.error_code == "job_timeout"
            assert updated.completed_at is not None
            assert updated.spec_version_id is None

        with acquire_job_lock(engine, run_id) as acquired:
            assert acquired is True

    finally:
        if job is not None:
            job.delete()

        queue.delete()

        with SessionLocal() as db:
            if run_id is not None:
                db.query(DesignRun).filter(
                    DesignRun.id == run_id
                ).delete()

            if project_id is not None:
                db.query(Project).filter(
                    Project.id == project_id
                ).delete()

            db.commit()
