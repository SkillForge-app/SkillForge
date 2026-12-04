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


def test_concurrent_answers_are_ignored(monkeypatch):
    run_id = uuid4()
    answers = []

    execute = Mock()
    monkeypatch.setattr(
        design_runs,
        "_execute_answers_job_locked",
        execute,
    )

    with acquire_job_lock(engine, run_id) as acquired:
        assert acquired is True

        design_runs.execute_answers_job(str(run_id), answers)

        execute.assert_not_called()

    design_runs.execute_answers_job(str(run_id), answers)

    execute.assert_called_once_with(str(run_id), answers)
