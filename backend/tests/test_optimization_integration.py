import os
from uuid import uuid4

import pytest
from rq import Queue, SimpleWorker
from rq.job import JobStatus

from backend.app.db.models import (
    EvaluationRun,
    EvaluationTask,
    OptimizationRun,
    Project,
    SpecVersion,
)
from backend.app.db.session import SessionLocal
from backend.app.queues import redis_connection
from backend.app.services.queue_failure import handle_queue_failure
from backend.tests.database_guard import is_safe_test_database


def test_optimization_real_queue_lifecycle(monkeypatch):
    from backend.app.core.config import settings

    if os.getenv("BE22_REDIS_INTEGRATION") != "1":
        pytest.skip("BE22 integration is not enabled")

    assert is_safe_test_database(os.getenv("DATABASE_URL", ""))
    assert redis_connection.ping()

    monkeypatch.setattr(settings, "OPTIMIZATION_ENABLED", False)

    queue = Queue(
        f"be22-integration-{uuid4().hex}",
        connection=redis_connection,
    )

    db = SessionLocal()
    project_id = None
    spec_id = None
    task_id = None
    evaluation_id = None
    run_id = None
    job = None

    try:
        project = Project(name=f"BE22 Integration {uuid4()}")
        db.add(project)
        db.commit()
        project_id = project.id

        spec = SpecVersion(
            project_id=project_id,
            version_number=1,
            spec_data={},
        )

        task = EvaluationTask(
            name=f"BE22-{uuid4()}",
            task_type="code_generation",
            config={},
        )

        db.add_all([spec, task])
        db.commit()

        spec_id = spec.id
        task_id = task.id

        evaluation = EvaluationRun(
            task_id=task_id,
            spec_version_id=spec_id,
            platform="claude_code",
            status="completed",
            live=False,
            report_data={"status": "completed"},
        )

        db.add(evaluation)
        db.commit()
        evaluation_id = evaluation.id

        run = OptimizationRun(
            spec_version_id=spec_id,
            evaluation_run_id=evaluation_id,
            status="queued",
            config={"mode": "fake"},
        )

        db.add(run)
        db.commit()
        run_id = run.id

        assert run.status == "queued"

        job = queue.enqueue(
            "backend.app.optimization_worker.run_optimization_job",
            str(run_id),
            job_timeout=30,
            on_failure=handle_queue_failure,
            result_ttl=60,
            failure_ttl=60,
        )

        worker = SimpleWorker(
            [queue],
            connection=redis_connection,
        )

        worker.work(burst=True)

        job.refresh()
        db.expire_all()

        updated = db.get(OptimizationRun, run_id)

        assert job.get_status() == JobStatus.FAILED
        assert updated is not None
        assert updated.status == "failed"
        assert updated.started_at is not None
        assert updated.completed_at is not None
        assert updated.error_message
        assert updated.best_spec_version_id is None

    finally:
        db.rollback()

        if job is not None:
            job.delete()

        queue.delete()

        for model, row_id in (
            (OptimizationRun, run_id),
            (EvaluationRun, evaluation_id),
            (SpecVersion, spec_id),
            (EvaluationTask, task_id),
            (Project, project_id),
        ):
            if row_id is not None:
                db.query(model).filter(
                    model.id == row_id
                ).delete()

        db.commit()
        db.close()
