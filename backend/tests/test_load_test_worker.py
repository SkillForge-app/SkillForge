from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from backend.app.services import design_runs


@pytest.mark.parametrize("operation", ["start", "answers"])
@pytest.mark.parametrize(
    ("marked", "pipeline_mode", "blocked"),
    [
        (True, "real", True),
        (True, "fake", False),
        (False, "real", False),
    ],
)
def test_worker_load_test_guard(
    monkeypatch, operation, marked, pipeline_mode, blocked
):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("SKILLFORGE_PIPELINE", pipeline_mode)
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "fake")

    run_id = uuid4()

    observation = SimpleNamespace(
        status="completed",
        platform="unknown",
        cost_usd=None,
    )

    monkeypatch.setattr(
        design_runs,
        "observe_queue_job",
        lambda *args: nullcontext(observation),
    )

    monkeypatch.setattr(
        design_runs,
        "_is_current_queue_execution",
        Mock(return_value=True),
    )

    monkeypatch.setattr(
        design_runs,
        "_read_design_platform",
        Mock(return_value="codex"),
    )

    monkeypatch.setattr(
        design_runs,
        "_read_design_cost",
        Mock(return_value=0.0),
    )

    monkeypatch.setattr(
        design_runs,
        "_read_design_observation",
        Mock(),
    )

    monkeypatch.setattr(
        design_runs,
        "get_current_job",
        Mock(
            return_value=SimpleNamespace(
                meta={"load_test": True} if marked else {}
            )
        ),
    )

    initialize = Mock(return_value=Mock())
    mark_failed = Mock()
    execute = Mock()

    monkeypatch.setattr(
        design_runs,
        "retry_initialization",
        initialize,
    )

    monkeypatch.setattr(
        design_runs,
        "_mark_pipeline_initialization_failed",
        mark_failed,
    )

    monkeypatch.setattr(
        design_runs,
        "execute_start",
        Mock(return_value=None),
    )

    monkeypatch.setattr(
        design_runs,
        "execute_answers",
        Mock(return_value=None),
    )

    monkeypatch.setattr(
        design_runs.asyncio,
        "run",
        execute,
    )

    if operation == "start":
        design_runs._execute_start_job_locked(str(run_id))
    else:
        design_runs._execute_answers_job_locked(
            str(run_id), []
        )

    if blocked:
        initialize.assert_not_called()
        execute.assert_not_called()
        mark_failed.assert_called_once_with(run_id)
        assert observation.status == "failed"
    else:
        initialize.assert_called_once_with(
            design_runs.get_pipeline
        )
        execute.assert_called_once()
        mark_failed.assert_not_called()
