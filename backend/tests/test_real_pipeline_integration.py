import asyncio

import pytest

from backend.app.pipeline.core_adapter import CorePipeline
from backend.app.pipeline.runner import RunState, start, answer
from backend.app.spec.validator import validate_spec


ANALYSIS = {
    "kind": "task",
    "domain": "writing/press-releases",
    "risk": "low",
    "mentioned_targets": [],
    "summary": "Writes press releases.",
    "needs_clarification": False,
    "questions": [],
}

QUESTIONS = [
    {"id": "q1", "text": "Who is it for?", "about": "audience"},
    {"id": "q2", "text": "What should it produce?", "about": "outputs"},
    {"id": "q3", "text": "Which platforms?", "about": "platforms"},
]


def test_real_pipeline_generates_valid_skill():
    pytest.importorskip("core.pipeline")

    from core.llm import FakeGateway, use_fake

    async def run():
        gateway = FakeGateway()
        with use_fake(gateway):
            state = await start(
                CorePipeline(fake=False),
                RunState(skill_id="be07-real-test"),
                "A skill that writes press releases",
                ["claude"],
            )

            assert state.status == "completed"
            assert state.error_code is None
            assert state.spec is not None
            assert validate_spec(state.spec).ok
            # Analyze (2), design (1), AI-14 descriptions (1).
            assert state.usage["calls"] == 4
            assert [call.prompt_id for call in gateway.calls] == [
                "analysis/safety",
                "analysis/request",
                "architect/generate",
                "writers/triggers",
            ]
            assert "claude" in state.descriptions
            assert state.descriptions["claude"].strip()
            assert len(state.progress) == 3

    asyncio.run(run())


def test_real_pipeline_clarification():
    pytest.importorskip("core.pipeline")

    from core.llm import FakeGateway, use_fake

    async def run():
        gateway = FakeGateway()

        gateway.register(
            "analysis/request",
            {
                **ANALYSIS,
                "needs_clarification": True,
                "questions": QUESTIONS,
            },
        )

        with use_fake(gateway):
            state = await start(
                CorePipeline(fake=False),
                RunState(skill_id="be07-clarification-test"),
                "help",
                ["claude"],
            )

            assert state.status == "needs_input"
            assert len(state.questions) == 3

            previous_calls = state.usage["calls"]

            gateway.register("analysis/request", ANALYSIS)

            state = await answer(
                CorePipeline(fake=False),
                state,
                [{"question_id": "q1", "text": "Our PR team"}],
            )

            assert state.status == "completed"
            assert state.error_code is None
            assert state.spec is not None
            assert validate_spec(state.spec).ok
            assert state.usage["calls"] > previous_calls

    asyncio.run(run())
