import asyncio
from contextlib import contextmanager
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from rq.timeouts import JobTimeoutException

from backend.app.services import design_runs


def test_design_execution_propagates_timeout():
    db = MagicMock()
    db.get.return_value = MagicMock()

    @contextmanager
    def session_factory():
        yield db

    async def failing_call(*args):
        raise JobTimeoutException("Execution timed out")

    with pytest.raises(JobTimeoutException):
        asyncio.run(
            design_runs._execute(
                session_factory,
                uuid4(),
                failing_call,
            )
        )

    db.rollback.assert_called_once()
    db.commit.assert_not_called()


@pytest.mark.parametrize("execution_type", ["start", "answers"])
def test_pipeline_initialization_propagates_timeout(
    monkeypatch, execution_type
):
    monkeypatch.setattr(
        design_runs,
        "_is_current_queue_execution",
        lambda *args, **kwargs: True,
    )

    def failing_pipeline():
        raise JobTimeoutException("Initialization timed out")

    monkeypatch.setattr(
        design_runs,
        "get_pipeline",
        failing_pipeline,
    )

    with pytest.raises(JobTimeoutException):
        if execution_type == "start":
            design_runs.execute_start_job(str(uuid4()))
        else:
            design_runs.execute_answers_job(str(uuid4()), [])
