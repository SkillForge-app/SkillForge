from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from backend.app.api.routes import design_runs
from backend.app.core.config import settings
from backend.app.pipeline.core_adapter import PipelineUnavailable


def test_pipeline_dependency_success(monkeypatch):
    pipeline = Mock()

    monkeypatch.setattr(
        design_runs,
        "get_pipeline",
        lambda: pipeline,
    )

    assert design_runs.pipeline_dependency() is pipeline


def test_pipeline_dependency_unavailable(monkeypatch):
    monkeypatch.setattr(
        design_runs,
        "get_pipeline",
        Mock(
            side_effect=PipelineUnavailable(
                "Pipeline unavailable"
            )
        ),
    )

    with pytest.raises(HTTPException) as error:
        design_runs.pipeline_dependency()

    assert error.value.status_code == 503
    assert error.value.detail == design_runs.QUEUE_ERROR_MESSAGE


def test_create_design_run_queue_failure(monkeypatch):
    monkeypatch.setattr(
        design_runs,
        "capture_trace_context",
        lambda: {
            "traceparent": (
                "00-0123456789abcdef0123456789abcdef"
                "-0123456789abcdef-01"
            )
        },
    )

    database = Mock()
    database.get.return_value = Mock()

    payload = SimpleNamespace(gap_check_enabled=False, gap_decision=None,
        project_id=uuid4(),
        request="Create a Python skill",
        targets=["claude"],
    )

    run = SimpleNamespace(gap_check_enabled=False, gap_decision=None,
        id=uuid4(),
        queue_job_id=str(uuid4()),
        status="queued",
        error_code=None,
        user_message=None,
        updated_at=None,
        completed_at=None,
    )

    monkeypatch.setattr(
        design_runs,
        "create_run",
        Mock(return_value=run),
    )

    enqueue = Mock(
        side_effect=ConnectionError(
            "Sensitive internal queue details"
        )
    )

    monkeypatch.setattr(
        design_runs.skills_queue,
        "enqueue",
        enqueue,
    )

    with pytest.raises(HTTPException) as error:
        design_runs.create_design_run(
            payload,
            database,
            Mock(role="admin"),
        )

    assert error.value.status_code == 503
    assert error.value.detail == design_runs.QUEUE_ERROR_MESSAGE

    assert run.status == "failed"
    assert run.error_code == "queue_unavailable"
    assert run.completed_at is not None
    assert run.updated_at == run.completed_at

    assert "Sensitive internal" not in run.user_message

    database.commit.assert_called_once()
    database.refresh.assert_called_once_with(run)

    enqueue.assert_called_once_with(
        "backend.app.services.design_runs.execute_start_job",
        str(run.id),
        job_id=run.queue_job_id,
        job_timeout=settings.DESIGN_JOB_TIMEOUT_SECONDS,
        on_failure=design_runs.handle_queue_failure,
        meta={
            "trace_context": {
                "traceparent": (
                    "00-0123456789abcdef0123456789abcdef"
                    "-0123456789abcdef-01"
                )
            }
        },
    )


def test_answers_claim_conflict(monkeypatch):
    run_id = uuid4()

    database = Mock()

    database.get.return_value = SimpleNamespace(gap_check_enabled=False, gap_decision=None, id=run_id, project_id=uuid4(), status='needs_input', analyzed={'questions': []}, usage={}, request_text='Create a test assistant', safety_conditions=[], step="analyze", queue_job_id=None, selected_targets=["claude"])

    payload = SimpleNamespace(answers=[])

    monkeypatch.setattr(
        design_runs,
        "claim_for_answers",
        Mock(return_value=False),
    )

    enqueue = Mock()

    monkeypatch.setattr(
        design_runs.skills_queue,
        "enqueue",
        enqueue,
    )

    with pytest.raises(HTTPException) as error:
        design_runs.answer_design_run(
            run_id,
            payload,
            database,
            Mock(role="admin"),
        )

    assert error.value.status_code == 409
    assert error.value.detail == "This run is already continuing"

    enqueue.assert_not_called()


def test_answers_queue_failure(monkeypatch):
    monkeypatch.setattr(
        design_runs,
        "capture_trace_context",
        lambda: {
            "traceparent": (
                "00-0123456789abcdef0123456789abcdef"
                "-0123456789abcdef-01"
            )
        },
    )

    run_id = uuid4()

    database = Mock()

    run = SimpleNamespace(gap_check_enabled=False, gap_decision=None, id=run_id, project_id=uuid4(), status='needs_input', analyzed={'questions': []}, error_code=None, user_message=None, updated_at=None, completed_at=None, usage={}, request_text='Create a test assistant', safety_conditions=[], step="analyze", queue_job_id=None, selected_targets=["claude"])

    database.get.return_value = run

    payload = SimpleNamespace(answers=[])

    claim = Mock(return_value=True)

    monkeypatch.setattr(
        design_runs,
        "claim_for_answers",
        claim,
    )

    enqueue = Mock(
        side_effect=ConnectionError(
            "Sensitive internal queue details"
        )
    )

    monkeypatch.setattr(
        design_runs.skills_queue,
        "enqueue",
        enqueue,
    )

    with pytest.raises(HTTPException) as error:
        design_runs.answer_design_run(
            run_id,
            payload,
            database,
            Mock(role="admin"),
        )

    assert error.value.status_code == 503
    assert error.value.detail == design_runs.QUEUE_ERROR_MESSAGE

    assert run.status == "needs_input"
    assert run.error_code == "queue_unavailable"
    assert run.updated_at is not None
    assert run.completed_at is None

    assert "Sensitive internal" not in run.user_message

    database.commit.assert_called_once()
    assert database.refresh.call_count == 2
    assert database.refresh.call_args_list[0].kwargs == {"with_for_update": True}
    assert database.refresh.call_args_list[1].kwargs == {}
    assert database.refresh.call_args_list[0].args == database.refresh.call_args_list[1].args

    queue_job_id = claim.call_args.args[2]

    enqueue.assert_called_once_with(
        "backend.app.services.design_runs.execute_answers_job",
        str(run_id),
        [],
        job_id=queue_job_id,
        job_timeout=settings.DESIGN_JOB_TIMEOUT_SECONDS,
        on_failure=design_runs.handle_queue_failure,
        meta={
            "trace_context": {
                "traceparent": (
                    "00-0123456789abcdef0123456789abcdef"
                    "-0123456789abcdef-01"
                )
            }
        },
    )


@pytest.mark.parametrize(
    "cursor",
    ["invalid", "-1", "1.5", ""],
)
def test_invalid_sse_cursor(cursor, monkeypatch):
    session_scope = Mock()

    monkeypatch.setattr(
        design_runs,
        "session_scope",
        session_scope,
    )

    with pytest.raises(HTTPException) as error:
        design_runs.design_run_events(
            uuid4(),
            Mock(),
            Mock(role="admin"),
            last_event_id=cursor,
        )

    assert error.value.status_code == 400
    assert error.value.detail == "Invalid Last-Event-ID"

    session_scope.assert_not_called()


@pytest.fixture(autouse=True)
def be14_mock_safety_screen(monkeypatch):
    from backend.app.pipeline.outcome import StepOutcome

    monkeypatch.setattr(
        design_runs,
        "get_pipeline",
        lambda: Mock(),
    )

    def allowed_analysis(*args, **kwargs):
        return StepOutcome(
            step="clarify" if kwargs.get("analyzed") else "analyze",
            status="ok",
            value={
                "request": kwargs["request_text"],
                "needs_clarification": False,
                "questions": [],
                "safety": {
                    "conditions": [],
                    "prompt_version": 1,
                },
            },
            usage={
                "calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
            },
        )

    monkeypatch.setattr(
        design_runs, "prequeue_analysis", allowed_analysis
    )
