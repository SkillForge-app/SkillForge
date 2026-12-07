from backend.tests.database_guard import is_safe_test_database

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4
from unittest.mock import Mock

from backend.app.db.session import engine
from backend.app.services import design_runs
from backend.app.services.job_lock import acquire_job_lock


def test_concurrent_start_is_ignored(monkeypatch):
    run_id = uuid4()

    execute = Mock()
    monkeypatch.setattr(
        design_runs,
        "_execute_start_job_locked",
        execute,
    )

    with acquire_job_lock(engine, run_id) as acquired:
        assert acquired is True

        design_runs.execute_start_job(str(run_id))

        execute.assert_not_called()

    design_runs.execute_start_job(str(run_id))

    execute.assert_called_once_with(str(run_id))


def test_concurrent_answers_wait_for_lock(monkeypatch):
    run_id = uuid4()
    answers = []
    started = Event()

    execute = Mock()

    monkeypatch.setattr(
        design_runs,
        "_execute_answers_job_locked",
        execute,
    )

    def submit_answers():
        started.set()
        design_runs.execute_answers_job(str(run_id), answers)

    with ThreadPoolExecutor(max_workers=1) as executor:
        with acquire_job_lock(engine, run_id) as acquired:
            assert acquired is True

            future = executor.submit(submit_answers)

            assert started.wait(timeout=5)

            execute.assert_not_called()

        future.result(timeout=10)

    execute.assert_called_once_with(str(run_id), answers)


def test_concurrent_spec_version_allocation():
    from backend.app.db.models import Project, SpecVersion
    from backend.app.db.session import SessionLocal

    assert is_safe_test_database(engine.url.render_as_string(hide_password=False))

    with SessionLocal() as db:
        project = Project(name="BE-07 Concurrent Versions")
        db.add(project)
        db.commit()
        project_id = project.id

    def create_version():
        with SessionLocal() as db:
            version = design_runs.add_spec_version(
                db,
                project_id,
                {"skill": {"name": "concurrency-test"}},
            )
            number = version.version_number
            db.commit()
            return number

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(create_version)
                for _ in range(2)
            ]
            versions = [
                future.result(timeout=15)
                for future in futures
            ]

        assert sorted(versions) == [1, 2]

    finally:
        with SessionLocal() as db:
            db.query(SpecVersion).filter(
                SpecVersion.project_id == project_id
            ).delete(synchronize_session=False)

            db.query(Project).filter(
                Project.id == project_id
            ).delete(synchronize_session=False)

            db.commit()


def test_advisory_lock_timeout():
    import pytest
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    from backend.app.services.job_lock import get_job_lock_key

    assert is_safe_test_database(engine.url.render_as_string(hide_password=False))

    run_id = uuid4()

    with acquire_job_lock(engine, run_id) as acquired:
        assert acquired is True

        with engine.connect() as connection:
            connection = connection.execution_options(
                isolation_level="AUTOCOMMIT"
            )

            try:
                connection.execute(
                    text("SET lock_timeout = '500ms'")
                )

                with pytest.raises(DBAPIError) as error:
                    connection.execute(
                        text("SELECT pg_advisory_lock(:key)"),
                        {"key": get_job_lock_key(run_id)},
                    )

                assert error.value.orig.sqlstate == "55P03"

            finally:
                connection.execute(text("RESET lock_timeout"))

    with acquire_job_lock(engine, run_id) as acquired:
        assert acquired is True


def test_stale_answers_execution_is_ignored(monkeypatch):
    from backend.app.db.models import DesignRun, Project
    from backend.app.db.session import SessionLocal

    assert is_safe_test_database(engine.url.render_as_string(hide_password=False))

    with SessionLocal() as db:
        project = Project(name=f"BE07 Stale Answers {uuid4()}")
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
        run.step = "clarify"
        db.commit()

    pipeline = Mock()

    monkeypatch.setattr(
        design_runs,
        "get_pipeline",
        pipeline,
    )

    try:
        design_runs.execute_answers_job(str(run_id), [])

        pipeline.assert_not_called()

        with SessionLocal() as db:
            updated = db.get(DesignRun, run_id)

            assert updated is not None
            assert updated.status == "running"
            assert updated.step == "clarify"

    finally:
        with SessionLocal() as db:
            db.query(DesignRun).filter(
                DesignRun.id == run_id
            ).delete()

            db.query(Project).filter(
                Project.id == project_id
            ).delete()

            db.commit()
