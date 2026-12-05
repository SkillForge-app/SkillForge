import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, TypeVar

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from core.llm import load_prompt, use_fake
from core.llm.errors import LLMUnavailable
from evaluation.benchmarks.dataset import PromptRecord, SkillRecord
from evaluation.trigger.data import TriggerProfile, TriggerRelease
from evaluation.trigger.evaluate import (
    PROMPT_ID,
    build_cases,
    run_evaluation,
    write_report,
)

T = TypeVar("T", bound=BaseModel)


class TriggerGateway:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def complete(
        self,
        prompt_id: str,
        inputs: Mapping[str, Any],
        output_model: type[T],
        *,
        model_role: str | None = None,
    ) -> T:
        self.calls.append(dict(inputs))
        assert prompt_id == PROMPT_ID
        load_prompt(prompt_id).render(inputs)
        if inputs["request"] == "PRIVATE_REQUEST_TO_FAIL":
            raise LLMUnavailable("PRIVATE_PROVIDER_ERROR")
        result = output_model.model_validate(
            {"should_load": inputs["request"].startswith("MATCH:")}
        )
        return result

    async def embed(
        self, texts: Sequence[str], *, model_role: str = "embedding"
    ) -> list[list[float]]:
        raise NotImplementedError


def sample_release(
    *, include_failure: bool = False
) -> tuple[TriggerRelease, tuple[TriggerProfile, ...]]:
    skill = SkillRecord(
        name="test-skill",
        title="Test Skill",
        kind="task",
        domain="writing/test",
        domain_area="writing",
        risk="low",
        technical=False,
        summary="Test summary",
        targets=["claude", "codex"],
        spec=None,
        review_status="reviewed",
        reviewer="reviewer",
    )
    prompts = [
        PromptRecord(
            id="test-skill/p-1",
            skill="test-skill",
            kind="test",
            text="MATCH: positive request",
            tags=[],
            closer_skill=None,
            domain="writing/test",
        ),
        PromptRecord(
            id="test-skill/p-2",
            skill="test-skill",
            kind="should_not_trigger",
            text="IGNORE: unrelated request",
            tags=["near-miss"],
            closer_skill=None,
            domain="writing/test",
        ),
    ]
    if include_failure:
        prompts.append(
            PromptRecord(
                id="test-skill/p-private",
                skill="test-skill",
                kind="test",
                text="PRIVATE_REQUEST_TO_FAIL",
                tags=[],
                closer_skill=None,
                domain="writing/test",
            )
        )
    release = TriggerRelease(
        dataset="test-dataset",
        version="1.0.0",
        dataset_sha256="a" * 64,
        skills=(skill,),
        prompts=tuple(prompts),
    )
    profiles = tuple(
        TriggerProfile(skill="test-skill", target=target, description=f"Trigger {target}")
        for target in skill.targets
    )
    return release, profiles


async def test_classifies_each_prompt_for_each_target_without_expected_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "fake")
    release, profiles = sample_release()
    gateway = TriggerGateway()
    with use_fake(gateway):  # type: ignore[arg-type]
        report, outcomes = await run_evaluation(
            release, profiles, "b" * 64, live=False
        )

    assert len(build_cases(release, profiles)) == 4
    assert len(outcomes) == len(gateway.calls) == 4
    assert all(set(call) == {"target", "trigger_description", "request"} for call in gateway.calls)
    assert all("expected" not in call for call in gateway.calls)
    assert report.status == "completed"
    assert report.metrics["true_positive"] == 2
    assert report.metrics["true_negative"] == 2
    assert report.metrics["accuracy"] == 1
    assert report.metrics["near_miss_false_positive_rate"] == 0
    assert set(report.by_skill_target) == {"test-skill/claude", "test-skill/codex"}


async def test_report_and_predictions_obey_schema_and_exclude_raw_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "fake")
    release, profiles = sample_release(include_failure=True)
    with use_fake(TriggerGateway()):  # type: ignore[arg-type]
        report, outcomes = await run_evaluation(
            release, profiles, "b" * 64, live=False
        )
    out = write_report(report, outcomes, tmp_path / "run")
    schema_path = (
        Path(__file__).resolve().parents[2] / "evaluation" / "trigger" / "report.schema.json"
    )
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    saved_report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    predictions = [
        json.loads(line)
        for line in (out / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    serialized = json.dumps([saved_report, predictions])

    assert report.status == "completed_with_errors"
    assert report.metrics["errors"] == {"provider_unavailable": 2}
    assert all(validator.is_valid(record) for record in [saved_report, *predictions])
    assert all("request" not in row and "error" not in row for row in predictions)
    assert "PRIVATE_REQUEST_TO_FAIL" not in serialized
    assert "PRIVATE_PROVIDER_ERROR" not in serialized
    assert "MATCH: positive request" not in serialized
    assert "Trigger claude" not in serialized


async def test_rejects_live_run_with_fake_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "fake")
    release, profiles = sample_release()

    with pytest.raises(RuntimeError, match="cannot use"):
        await run_evaluation(release, profiles, "b" * 64, live=True)
