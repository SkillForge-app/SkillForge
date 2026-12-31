"""BE-14: Run safety-aware analysis before starting a design job."""

import asyncio
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from fastapi import HTTPException

from backend.app.pipeline.outcome import DesignPipeline, StepOutcome
from backend.app.pipeline.safety_adapter import (
    ScreeningRejected,
    blocked_category,
)
from backend.app.services.usage_limits import resolve_skill_budget


def prequeue_analysis(
    pipeline: DesignPipeline,
    *,
    request_text: str,
    targets: Sequence[str],
    analyzed: dict[str, Any] | None = None,
    answers: list[dict[str, Any]] | None = None,
    skill_id: str | None = None,
    spent_usd: float = 0.0,
) -> StepOutcome:
    if spent_usd >= resolve_skill_budget():
        raise HTTPException(429, "Skill budget exceeded.")

    factory = getattr(pipeline, "budget_context", None)

    if factory is None:
        raise HTTPException(
            503, "Safety budget context unavailable."
        )

    try:
        with factory(skill_id, spent_usd) as context:
            if analyzed is None:
                result = asyncio.run(
                    pipeline.analyze(request_text, list(targets))
                )
            else:
                result = asyncio.run(
                    pipeline.clarify(analyzed, answers or [])
                )

            usage = asdict(context.totals)

            def reject(code: int, message: str) -> None:
                raise ScreeningRejected(
                    HTTPException(code, message),
                    usage,
                )

            if result.status == "blocked":
                raise ScreeningRejected(
                    HTTPException(
                        422,
                        result.user_message or "Request rejected.",
                    ),
                    usage,
                    error_code="request_blocked",
                    category=blocked_category(result.error_code),
                )

            if (
                result.error_code == "budget_exceeded"
                or context.exhausted
            ):
                reject(429, "Skill budget exceeded.")

            if result.status == "retry_later":
                reject(503, "Safety analysis unavailable.")

            if result.status not in ("ok", "needs_input"):
                reject(
                    422 if result.error_code == "invalid_request" else 503,
                    result.user_message or "Analysis failed.",
                )

            value = result.value

            if not isinstance(value, dict):
                raise ScreeningRejected(
                    HTTPException(503, "Analysis unavailable."),
                    usage,
                )

            clearance = value.get("safety")

            if not isinstance(clearance, dict):
                raise ScreeningRejected(
                    HTTPException(503, "Safety clearance unavailable."),
                    usage,
                )

            conditions = clearance.get("conditions")
            version = clearance.get("prompt_version")

            allowed = {
                "authorized_use_only",
                "no_operational_harm",
                "professional_disclaimer",
                "crisis_resources",
                "privacy_protection",
                "age_appropriate",
            }

            if (
                not isinstance(conditions, list)
                or not all(
                    isinstance(item, str) and item in allowed
                    for item in conditions
                )
                or len(conditions) != len(set(conditions))
                or type(version) is not int
                or version < 1
            ):
                reject(503, "Invalid safety clearance.")

            if value.get("needs_clarification") is not (
                result.status == "needs_input"
            ):
                reject(503, "Inconsistent analysis result.")

            if value.get("request") != request_text.strip():
                reject(503, "Analysis request mismatch.")

            if analyzed is not None and result.status == "needs_input":
                reject(503, "Unexpected clarification loop.")

            return StepOutcome(
                step=result.step,
                status=result.status,
                value=value,
                user_message=result.user_message,
                error_code=result.error_code,
                issues=result.issues,
                usage=usage,
            )

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            503, "Safety analysis unavailable."
        ) from exc
