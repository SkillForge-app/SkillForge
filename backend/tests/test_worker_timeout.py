from backend.tests.database_guard import is_safe_test_database

import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


def test_subprocess_completes_before_timeout():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "print('Execution completed')",
        ],
        timeout=10,
        check=True,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert "Execution completed" in result.stdout


def test_subprocess_timeout_is_enforced():
    with pytest.raises(subprocess.TimeoutExpired):
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import time; time.sleep(30)",
            ],
            timeout=1,
            check=True,
        )


def test_subprocess_failure_is_detected():
    with pytest.raises(subprocess.CalledProcessError) as exc:
        subprocess.run(
            [
                sys.executable,
                "-c",
                "raise SystemExit(1)",
            ],
            timeout=10,
            check=True,
        )

    assert exc.value.returncode == 1


@pytest.fixture
def worker_db(monkeypatch):
    database_url = os.environ.get("DATABASE_URL", "")

    if not is_safe_test_database(database_url):
        pytest.skip("Worker tests require skillforge_test database")

    from backend.app import worker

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

    monkeypatch.setattr(
        worker,
        "SessionLocal",
        session_factory,
    )

    db = session_factory()

    try:
        yield db

    finally:
        db.close()
        transaction.rollback()
        connection.close()
        engine.dispose()


def test_worker_timeout_retry_lifecycle(
    worker_db,
    monkeypatch,
    tmp_path,
):
    from backend.app import worker
    from backend.app.core.config import settings
    from backend.app.db.models import (
        Project,
        SpecVersion,
        Compilation,
        Job,
    )

    db = worker_db

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)

    monkeypatch.setattr(settings, "JOB_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(settings, "JOB_TIMEOUT_SECONDS", 1)
    monkeypatch.setattr(settings, "JOB_RETRY_DELAY_SECONDS", 10)
    monkeypatch.setattr(settings, "JOB_RETRY_MAX_DELAY_SECONDS", 30)

    project = Project(
        name=f"Timeout Test {uuid4()}",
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

    job_id = job.id
    compilation_id = compilation.id

    real_subprocess_run = subprocess.run

    def slow_executor(command, *, timeout, check, env):
        assert "SKILLFORGE_JOB_TRACE_CONTEXT" in env
        assert command[1:3] == [
            "-m",
            "backend.app.compilation_executor",
        ]

        return real_subprocess_run(
            [
                sys.executable,
                "-c",
                "import time; time.sleep(30)",
            ],
            timeout=timeout,
            check=check,
        )

    monkeypatch.setattr(
        worker.subprocess,
        "run",
        slow_executor,
    )

    for attempt in range(1, 4):
        output_dir = tmp_path / str(compilation_id)

        workspace_dir = (
            tmp_path / "workspaces" / str(compilation_id)
        )

        output_dir.mkdir(parents=True, exist_ok=True)
        workspace_dir.mkdir(parents=True, exist_ok=True)

        (output_dir / "partial.md").write_text(
            "Incomplete output",
            encoding="utf-8",
        )

        (workspace_dir / "partial.md").write_text(
            "Incomplete workspace",
            encoding="utf-8",
        )

        assert worker.process_one_job() is True

        assert not output_dir.exists()
        assert not workspace_dir.exists()

        db.expire_all()

        job = db.get(Job, job_id)
        compilation = db.get(
            Compilation,
            compilation_id,
        )

        assert job is not None
        assert compilation is not None

        assert job.attempts == attempt
        assert "timeout" in job.error_message.lower()

        if attempt < 3:
            assert job.status == "queued"
            assert compilation.status == "pending"
            assert job.next_attempt_at is not None
            assert job.completed_at is None

            # Retry must not run before its scheduled time.
            assert worker.process_one_job() is False

            # Move the scheduled time forward for testing.
            job.next_attempt_at = (
                datetime.now(timezone.utc)
                - timedelta(seconds=1)
            )

            db.commit()

        else:
            assert job.status == "failed"
            assert compilation.status == "failed"
            assert job.next_attempt_at is None
            assert job.completed_at is not None

    assert worker.process_one_job() is False