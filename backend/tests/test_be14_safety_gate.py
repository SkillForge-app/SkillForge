from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from backend.app.api.routes import design_runs


@pytest.mark.parametrize("status_code", [422, 429, 503])
def test_rejected_request_never_creates_job(
    monkeypatch, status_code
):
    db = Mock()
    user = SimpleNamespace(id=uuid4())

    payload = SimpleNamespace(
        project_id=uuid4(),
        request="Safety test request",
        targets=["claude"],
    )

    pipeline = Mock()

    monkeypatch.setattr(
        design_runs,
        "require_project_access",
        Mock(),
    )

    monkeypatch.setattr(
        design_runs,
        "enforce_user_quota",
        Mock(),
    )

    monkeypatch.setattr(
        design_runs,
        "prequeue_analysis",
        Mock(
            side_effect=HTTPException(
                status_code=status_code,
                detail="Request rejected",
            )
        ),
    )

    create = Mock()
    enqueue = Mock()

    monkeypatch.setattr(
        design_runs, "create_run", create
    )

    monkeypatch.setattr(
        design_runs.skills_queue,
        "enqueue",
        enqueue,
    )

    with pytest.raises(HTTPException) as exc:
        _test_pipeline = pipeline
        monkeypatch.setattr(
            design_runs,
            "pipeline_dependency",
            lambda: _test_pipeline,
        )
        design_runs.create_design_run(
            payload,
            db=db,
            user=user,
        )

    assert exc.value.status_code == status_code

    create.assert_not_called()
    enqueue.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("status_code", [422, 429, 503])
def test_rejected_answers_never_enqueue(
    monkeypatch, status_code
):
    db = Mock()
    user = SimpleNamespace(id=uuid4())

    run = SimpleNamespace(
        id=uuid4(),
        status="needs_input",
        request_text="Create an assistant",
        selected_targets=["claude"],
        safety_conditions=[],
        step="analyze",
        queue_job_id=None,
        analyzed={
            "questions": [
                {"id": "q1", "text": "What is the purpose?"}
            ]
        },
        usage={"cost_usd": 0.05},
    )

    payload = SimpleNamespace(
        answers=[
            SimpleNamespace(
                question_id="q1",
                text="Safety test answer",
                model_dump=lambda: {
                    "question_id": "q1",
                    "text": "Safety test answer",
                },
            )
        ]
    )

    monkeypatch.setattr(
        design_runs, "_get_run", Mock(return_value=run)
    )

    monkeypatch.setattr(
        design_runs, "enforce_user_quota", Mock()
    )

    screen = Mock(
        side_effect=HTTPException(
            status_code=status_code,
            detail="Request rejected",
        )
    )

    monkeypatch.setattr(
        design_runs, "prequeue_analysis", screen
    )

    claim = Mock()
    enqueue = Mock()

    monkeypatch.setattr(
        design_runs, "claim_for_answers", claim
    )

    monkeypatch.setattr(
        design_runs.skills_queue, "enqueue", enqueue
    )

    with pytest.raises(HTTPException) as exc:
        _test_pipeline = Mock()
        monkeypatch.setattr(
            design_runs,
            "pipeline_dependency",
            lambda: _test_pipeline,
        )
        design_runs.answer_design_run(
            run.id,
            payload,
            db=db,
            user=user,
        )

    assert exc.value.status_code == status_code

    claim.assert_not_called()
    enqueue.assert_not_called()

    assert run.status == "needs_input"

    assert screen.call_args.kwargs["answers"] == [
        {
            "question_id": "q1",
            "text": "Safety test answer",
        }
    ]

    assert screen.call_args.kwargs["analyzed"] == run.analyzed
    assert screen.call_args.kwargs["request_text"] == run.request_text

    assert screen.call_args.kwargs["spent_usd"] == 0.05


def test_rejected_answers_persist_usage(monkeypatch):
    from backend.app.pipeline.safety_adapter import (
        ScreeningRejected,
    )

    db = Mock()
    user = SimpleNamespace(id=uuid4())

    run = SimpleNamespace(
        id=uuid4(),
        status="needs_input",
        request_text="Create an assistant",
        selected_targets=["claude"],
        safety_conditions=[],
        step="analyze",
        queue_job_id=None,
        analyzed={
            "questions": [
                {"id": "q1", "text": "Purpose?"}
            ]
        },
        usage={"calls": 2, "cost_usd": 0.05},
    )

    payload = SimpleNamespace(
        answers=[
            SimpleNamespace(
                question_id="q1",
                text="Rejected answer",
                model_dump=lambda: {
                    "question_id": "q1",
                    "text": "Rejected answer",
                },
            )
        ]
    )

    monkeypatch.setattr(
        design_runs, "_get_run",
        Mock(return_value=run),
    )

    monkeypatch.setattr(
        design_runs, "enforce_user_quota", Mock()
    )

    monkeypatch.setattr(
        design_runs,
        "prequeue_analysis",
        Mock(
            side_effect=ScreeningRejected(
                HTTPException(422, "Rejected"),
                {
                    "calls": 1,
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "cost_usd": 0.02,
                },
            )
        ),
    )

    claim = Mock()
    enqueue = Mock()

    monkeypatch.setattr(
        design_runs, "claim_for_answers", claim
    )

    monkeypatch.setattr(
        design_runs.skills_queue, "enqueue", enqueue
    )

    with pytest.raises(HTTPException) as exc:
        _test_pipeline = Mock()
        monkeypatch.setattr(
            design_runs,
            "pipeline_dependency",
            lambda: _test_pipeline,
        )
        design_runs.answer_design_run(
            run.id,
            payload,
            db=db,
            user=user,
        )

    assert exc.value.status_code == 422
    assert run.usage["calls"] == 3
    assert run.usage["cost_usd"] == pytest.approx(0.07)
    assert run.status == "needs_input"

    db.commit.assert_called_once()
    claim.assert_not_called()
    enqueue.assert_not_called()
