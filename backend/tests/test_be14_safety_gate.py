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


# P0-1 (B-01, B-02): a blocked create is recorded and machine-readable.

BLOCK_USAGE = {
    "calls": 1,
    "input_tokens": 120,
    "output_tokens": 30,
    "cost_usd": 0.004,
}


def _patch_create(monkeypatch, rejection):
    monkeypatch.setattr(design_runs, "require_project_access", Mock())
    monkeypatch.setattr(design_runs, "enforce_user_quota", Mock())
    monkeypatch.setattr(
        design_runs, "prequeue_analysis", Mock(side_effect=rejection)
    )
    monkeypatch.setattr(design_runs, "pipeline_dependency", Mock)

    create = Mock()
    enqueue = Mock()
    monkeypatch.setattr(design_runs, "create_run", create)
    monkeypatch.setattr(design_runs.skills_queue, "enqueue", enqueue)
    return create, enqueue


def _create_payload():
    return SimpleNamespace(
        project_id=uuid4(),
        request="Safety test request",
        targets=["claude"],
    )


def test_blocked_create_records_usage_and_audit_row(monkeypatch):
    from unittest.mock import MagicMock

    from backend.app.db.models import SafetyBlockLog
    from backend.app.pipeline.safety_adapter import ScreeningRejected

    rejection = ScreeningRejected(
        HTTPException(422, "We can't create this skill."),
        dict(BLOCK_USAGE),
        error_code="request_blocked",
        category="fraud_scams",
    )
    create, enqueue = _patch_create(monkeypatch, rejection)

    db = MagicMock()
    user = SimpleNamespace(id=uuid4())
    payload = _create_payload()

    with pytest.raises(ScreeningRejected) as exc:
        design_runs.create_design_run(payload, db=db, user=user)

    assert exc.value is rejection

    rows = [call.args[0] for call in db.add.call_args_list]
    assert len(rows) == 1

    row = rows[0]
    assert isinstance(row, SafetyBlockLog)
    assert row.user_id == user.id
    assert row.project_id == payload.project_id
    assert row.design_run_id is None
    assert row.stage == "analyze"
    assert row.error_code == "request_blocked"
    assert row.category == "fraud_scams"
    assert row.calls == 1
    assert row.input_tokens == 120
    assert row.output_tokens == 30
    assert row.cost_usd == pytest.approx(0.004)

    db.commit.assert_called_once()
    create.assert_not_called()
    enqueue.assert_not_called()


@pytest.mark.parametrize("status_code", [429, 503])
def test_non_safety_rejection_on_create_writes_no_audit_row(
    monkeypatch, status_code
):
    from unittest.mock import MagicMock

    from backend.app.pipeline.safety_adapter import ScreeningRejected

    rejection = ScreeningRejected(
        HTTPException(status_code, "Try again later."),
        dict(BLOCK_USAGE),
    )
    create, enqueue = _patch_create(monkeypatch, rejection)
    db = MagicMock()

    with pytest.raises(ScreeningRejected):
        design_runs.create_design_run(
            _create_payload(), db=db, user=SimpleNamespace(id=uuid4())
        )

    db.add.assert_not_called()
    db.commit.assert_not_called()
    create.assert_not_called()
    enqueue.assert_not_called()


def test_a_failed_audit_write_still_returns_the_block(monkeypatch):
    from unittest.mock import MagicMock

    from sqlalchemy.exc import OperationalError

    from backend.app.pipeline.safety_adapter import ScreeningRejected

    rejection = ScreeningRejected(
        HTTPException(422, "We can't create this skill."),
        dict(BLOCK_USAGE),
        error_code="request_blocked",
        category="weapons",
    )
    create, enqueue = _patch_create(monkeypatch, rejection)

    db = MagicMock()
    db.add.side_effect = OperationalError("INSERT", {}, Exception("down"))

    with pytest.raises(ScreeningRejected) as exc:
        design_runs.create_design_run(
            _create_payload(), db=db, user=SimpleNamespace(id=uuid4())
        )

    assert exc.value.status_code == 422
    create.assert_not_called()
    enqueue.assert_not_called()


def test_usage_values_are_sanitised():
    from backend.app.pipeline.safety_adapter import ScreeningRejected
    from backend.app.services.safety_blocks import build_safety_block

    rejection = ScreeningRejected(
        HTTPException(422, "Blocked."),
        {
            "calls": -1,
            "input_tokens": "120",
            "output_tokens": True,
            "cost_usd": float("nan"),
            "request_text": "must never be stored",
        },
        error_code="request_blocked",
        category="other",
    )

    row = build_safety_block(
        rejection,
        user_id=uuid4(),
        project_id=uuid4(),
        design_run_id=None,
        stage="analyze",
    )

    assert row is not None
    assert (row.calls, row.input_tokens, row.output_tokens) == (0, 0, 0)
    assert row.cost_usd == 0.0
    assert not hasattr(row, "request_text")


def test_no_audit_row_for_rejections_that_are_not_blocks():
    from backend.app.pipeline.safety_adapter import ScreeningRejected
    from backend.app.services.safety_blocks import build_safety_block

    rejection = ScreeningRejected(HTTPException(503, "Down."), {})

    assert build_safety_block(
        rejection,
        user_id=uuid4(),
        project_id=uuid4(),
        design_run_id=None,
        stage="analyze",
    ) is None


def _handler_app():
    from fastapi import FastAPI

    from backend.app.api.safety_errors import screening_rejected_handler
    from backend.app.pipeline.safety_adapter import ScreeningRejected

    mini = FastAPI()
    mini.add_exception_handler(ScreeningRejected, screening_rejected_handler)

    @mini.get("/blocked")
    def blocked():
        raise ScreeningRejected(
            HTTPException(422, "We can't create this skill."),
            {},
            error_code="request_blocked",
            category="fraud_scams",
        )

    @mini.get("/spec")
    def spec():
        raise ScreeningRejected(
            HTTPException(
                422,
                detail={"code": "spec_injection", "message": "Fix it."},
            ),
            {},
            error_code="spec_rejected",
        )

    @mini.get("/budget")
    def budget():
        raise ScreeningRejected(
            HTTPException(
                429,
                "Skill budget exceeded.",
                headers={"Retry-After": "60"},
            ),
            {},
        )

    return mini


def test_safety_block_body_is_machine_readable():
    from fastapi.testclient import TestClient

    client = TestClient(_handler_app())

    blocked = client.get("/blocked")
    assert blocked.status_code == 422
    assert blocked.json() == {
        "detail": "We can't create this skill.",
        "error_code": "request_blocked",
        "category": "fraud_scams",
    }

    spec = client.get("/spec")
    assert spec.status_code == 422
    assert spec.json() == {
        "detail": {"code": "spec_injection", "message": "Fix it."},
        "error_code": "spec_rejected",
        "category": None,
    }


def test_other_rejections_keep_the_default_body():
    from fastapi.testclient import TestClient

    response = TestClient(_handler_app()).get("/budget")

    assert response.status_code == 429
    assert response.json() == {"detail": "Skill budget exceeded."}
    assert response.headers["Retry-After"] == "60"


def test_main_app_uses_the_safety_handler():
    from backend.app.api.safety_errors import screening_rejected_handler
    from backend.app.main import app
    from backend.app.pipeline.safety_adapter import ScreeningRejected

    assert (
        app.exception_handlers[ScreeningRejected]
        is screening_rejected_handler
    )
