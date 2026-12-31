import asyncio
from unittest.mock import AsyncMock

import pytest

from backend.app.pipeline.runner import (
    RunState,
    continue_screened_design,
)
from backend.tests.pipeline_stubs import (
    ScriptedPipeline,
    analyzed,
    ok,
    valid_spec,
)


def make_state():
    value = analyzed()

    value["safety"] = {
        "conditions": ["privacy_protection"],
        "prompt_version": 1,
    }

    return RunState(
        status="queued",
        analyzed=value,
        safety_conditions=["privacy_protection"],
    )


def test_screened_design_does_not_repeat_analysis():
    pipeline = ScriptedPipeline(
        design=ok("design", valid_spec())
    )

    state = make_state()

    result = asyncio.run(
        continue_screened_design(pipeline, state)
    )

    assert result.status == "completed"
    assert result.spec is not None
    assert pipeline.steps == ["design"]


@pytest.mark.parametrize(
    "clearance",
    [
        None,
        {},
        {"conditions": [], "prompt_version": 0},
        {"conditions": [], "prompt_version": True},
        {"conditions": ["unknown"], "prompt_version": 1},
        {
            "conditions": [
                "privacy_protection",
                "privacy_protection",
            ],
            "prompt_version": 1,
        },
    ],
)
def test_invalid_clearance_never_starts_design(clearance):
    pipeline = ScriptedPipeline()
    pipeline.design = AsyncMock()

    state = make_state()
    state.analyzed["safety"] = clearance

    result = asyncio.run(
        continue_screened_design(pipeline, state)
    )

    assert result.status == "failed"
    pipeline.design.assert_not_called()


def test_mismatched_conditions_never_start_design():
    pipeline = ScriptedPipeline()
    pipeline.design = AsyncMock()

    state = make_state()
    state.safety_conditions = []

    result = asyncio.run(
        continue_screened_design(pipeline, state)
    )

    assert result.status == "failed"
    pipeline.design.assert_not_called()


def test_open_questions_never_start_design():
    pipeline = ScriptedPipeline()
    pipeline.design = AsyncMock()

    state = make_state()
    state.analyzed["needs_clarification"] = True

    result = asyncio.run(
        continue_screened_design(pipeline, state)
    )

    assert result.status == "failed"
    pipeline.design.assert_not_called()


def test_missing_analysis_never_starts_design():
    pipeline = ScriptedPipeline()
    pipeline.design = AsyncMock()

    result = asyncio.run(
        continue_screened_design(
            pipeline,
            RunState(status="queued"),
        )
    )

    assert result.status == "failed"
    pipeline.design.assert_not_called()


# P0-1 (B-01, B-02): blocked answers get the same shape and an audit row.


def test_blocked_answers_record_usage_and_audit_row(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock, Mock
    from uuid import uuid4

    from fastapi import HTTPException

    from backend.app.api.routes import design_runs
    from backend.app.db.models import SafetyBlockLog
    from backend.app.pipeline.safety_adapter import ScreeningRejected

    db = MagicMock()
    user = SimpleNamespace(id=uuid4())

    run = SimpleNamespace(
        id=uuid4(),
        project_id=uuid4(),
        status="needs_input",
        request_text="Create an assistant",
        selected_targets=["claude"],
        safety_conditions=[],
        step="analyze",
        queue_job_id=None,
        analyzed={"questions": [{"id": "q1", "text": "Purpose?"}]},
        usage={"calls": 2, "cost_usd": 0.05},
    )

    payload = SimpleNamespace(
        answers=[
            SimpleNamespace(
                question_id="q1",
                text="Blocked answer",
                model_dump=lambda: {
                    "question_id": "q1",
                    "text": "Blocked answer",
                },
            )
        ]
    )

    rejection = ScreeningRejected(
        HTTPException(422, "We can't create this skill."),
        {
            "calls": 1,
            "input_tokens": 50,
            "output_tokens": 10,
            "cost_usd": 0.02,
        },
        error_code="request_blocked",
        category="weapons",
    )

    monkeypatch.setattr(design_runs, "_get_run", Mock(return_value=run))
    monkeypatch.setattr(design_runs, "enforce_user_quota", Mock())
    monkeypatch.setattr(
        design_runs, "prequeue_analysis", Mock(side_effect=rejection)
    )
    monkeypatch.setattr(design_runs, "pipeline_dependency", Mock)

    claim = Mock()
    enqueue = Mock()
    monkeypatch.setattr(design_runs, "claim_for_answers", claim)
    monkeypatch.setattr(design_runs.skills_queue, "enqueue", enqueue)

    with pytest.raises(ScreeningRejected) as exc:
        design_runs.answer_design_run(run.id, payload, db=db, user=user)

    assert exc.value.status_code == 422
    assert exc.value.error_code == "request_blocked"
    assert exc.value.category == "weapons"

    rows = [call.args[0] for call in db.add.call_args_list]
    assert len(rows) == 1

    row = rows[0]
    assert isinstance(row, SafetyBlockLog)
    assert row.user_id == user.id
    assert row.project_id == run.project_id
    assert row.design_run_id == run.id
    assert row.stage == "clarify"
    assert row.category == "weapons"
    # The row holds this screen's usage; the run keeps the running total.
    assert row.calls == 1
    assert row.cost_usd == pytest.approx(0.02)
    assert run.usage["calls"] == 3
    assert run.usage["cost_usd"] == pytest.approx(0.07)

    db.commit.assert_called_once()
    claim.assert_not_called()
    enqueue.assert_not_called()
