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
