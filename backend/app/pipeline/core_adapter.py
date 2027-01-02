"""Backend adapter for the AI design pipeline.

AI dependencies are imported lazily through import_ai_module.
Evaluation operations use evaluation_adapter and share the
same lazy import boundary.

SKILLFORGE_PIPELINE selects real or fake execution.
"""

import os
from dataclasses import asdict, replace
from importlib import import_module
from collections.abc import Sequence
from typing import Any

from backend.app.pipeline.outcome import (
    DesignPipeline,
    ProgressCallback,
    StepOutcome,
)


class PipelineUnavailable(RuntimeError):
    """The `ai/` package is not installed in this environment."""


def import_ai_module(name: str) -> Any:
    """Load an optional AI dependency without changing sys.path."""
    try:
        return import_module(name)
    except ImportError as exc:
        raise PipelineUnavailable(
            "Required AI dependency is unavailable."
        ) from exc


def _import_core():
    analysis = import_ai_module("core.analysis")
    pipeline = import_ai_module("core.pipeline")

    return analysis, pipeline



def _outcome(result: Any) -> StepOutcome:
    return StepOutcome(
        step=result.step,
        status=result.status,
        value=(
            result.value.model_dump(mode="json")
            if result.value is not None
            else None
        ),
        user_message=result.user_message,
        error_code=result.error_code,
        issues=[
            issue.model_dump(mode="json")
            for issue in result.issues
        ],
        usage=result.usage.model_dump(mode="json"),
        # Older ai/ packages have no reference_files: then there are none.
        reference_files=dict(getattr(result, "reference_files", None) or {}),
    )


class CorePipeline:
    """Adapts an AIPipeline to the backend's DesignPipeline."""

    def __init__(
        self,
        inner: Any | None = None,
        *,
        fake: bool = False,
    ):
        analysis, pipeline = _import_core()

        self._analysis = analysis

        if inner is None:
            inner = (
                pipeline.FakePipeline()
                if fake
                else pipeline.RealPipeline()
            )

        self._inner = inner
        self._write_descriptions = (
            not fake and isinstance(inner, pipeline.RealPipeline)
        )


    def budget_context(self, skill_id: str | None, spent_usd: float):
        llm = import_ai_module("core.llm")
        get_limits = llm.get_limits
        skill_run = llm.skill_run

        from backend.app.core.config import settings
        from backend.app.services.usage_limits import validate_limits

        validate_limits()

        configured_budget = settings.USER_SKILL_BUDGET_USD
        ai_budget = get_limits().skill_budget_usd

        budget = (
            configured_budget
            if ai_budget is None
            else min(configured_budget, ai_budget)
        )

        return skill_run(
            skill_id,
            spent_usd=spent_usd,
            budget_usd=budget,
        )

    async def analyze(
        self,
        text: str,
        targets: Sequence[str],
    ) -> StepOutcome:
        return _outcome(
            await self._inner.analyze(
                text,
                selected_targets=list(targets),
            )
        )

    async def clarify(
        self,
        analyzed: dict[str, Any],
        answers: Sequence[dict[str, Any]],
    ) -> StepOutcome:
        request = self._analysis.AnalyzedRequest.model_validate(
            analyzed
        )

        parsed = [
            self._analysis.Answer.model_validate(item)
            for item in answers
        ]

        return _outcome(
            await self._inner.clarify(request, parsed)
        )

    async def design(
        self,
        analyzed: dict[str, Any],
        existing_names: Sequence[str],
        on_progress: ProgressCallback | None = None,
    ) -> StepOutcome:
        request = self._analysis.AnalyzedRequest.model_validate(
            analyzed
        )

        def forward(event: Any) -> None:
            if on_progress is not None:
                on_progress(event.model_dump(mode="json"))

        result = await self._inner.design(
            request,
            existing_names=list(existing_names),
            on_progress=forward,
        )

        outcome = _outcome(result)

        if (
            outcome.status != "ok"
            or result.value is None
            or not self._write_descriptions
        ):
            return outcome

        return await self._attach_descriptions(outcome, result.value)

    async def _attach_descriptions(
        self,
        outcome: StepOutcome,
        spec: Any,
    ) -> StepOutcome:
        writers = import_module("core.agents.writers.triggers")
        llm = import_module("core.llm")

        descriptions: dict[str, str] = {}
        status = outcome.status
        error_code = outcome.error_code
        user_message = outcome.user_message

        with llm.track_usage() as usage:
            try:
                async with llm.step_deadline("design"):
                    descriptions = await writers.write_descriptions(spec)

            except writers.WriterRefused:
                status = "blocked"
                error_code = "description_refused"
                user_message = "The skill description could not be generated."

            except writers.WriterUnavailable:
                status = "retry_later"
                error_code = "provider_unavailable"
                user_message = "Please try again later."

            except llm.BudgetExceeded:
                status = "failed"
                error_code = "budget_exceeded"
                user_message = "The skill budget has been exceeded."

            except (llm.DeadlineExceeded, TimeoutError):
                status = "retry_later"
                error_code = "deadline_exceeded"
                user_message = "Please try again later."

        combined_usage = dict(outcome.usage)

        for key, value in asdict(usage).items():
            if isinstance(value, (int, float)):
                previous = combined_usage.get(key, 0)
                if isinstance(previous, (int, float)):
                    combined_usage[key] = previous + value

        return replace(
            outcome,
            status=status,
            value=outcome.value if status == "ok" else None,
            descriptions=descriptions if status == "ok" else {},
            reference_files=outcome.reference_files if status == "ok" else {},
            usage=combined_usage,
            error_code=error_code,
            user_message=user_message,
        )


def get_pipeline() -> DesignPipeline:
    """FastAPI dependency for selecting the AI pipeline."""

    mode = os.getenv(
        "SKILLFORGE_PIPELINE", "real"
    ).strip().lower()

    if mode not in {"real", "fake"}:
        raise PipelineUnavailable(
            f"SKILLFORGE_PIPELINE must be 'real' or 'fake', not '{mode}'"
        )

    return CorePipeline(fake=(mode == "fake"))
