"""BE-14: Adapter for the AI-06 request safety contract."""

import asyncio
from collections.abc import Mapping, Sequence
from importlib import import_module
from typing import Any

from fastapi import HTTPException

from backend.app.schemas.safety import (
    HARM_CATEGORIES,
    HarmCategory,
    SafetyErrorCode,
)

__all__ = [
    "HARM_CATEGORIES",
    "ScreeningRejected",
    "blocked_category",
    "budgeted_screen",
    "harm_category",
    "screen_before_job",
    "screen_request",
]


class ScreeningRejected(HTTPException):
    """A rejected screening with its reported usage.

    P0-1: `error_code` and `category` say whether the rejection is a safety
    block (request_blocked or spec_rejected) and which harm it is. They are
    None for budget and provider errors. Wrapping a rejection keeps them.
    """

    def __init__(
        self,
        error: HTTPException,
        usage: dict[str, Any],
        *,
        error_code: SafetyErrorCode | None = None,
        category: HarmCategory | None = None,
    ) -> None:
        super().__init__(
            status_code=error.status_code,
            detail=error.detail,
            headers=error.headers,
        )
        self.usage = usage
        self.error_code: SafetyErrorCode | None = (
            error_code
            if error_code is not None
            else getattr(error, "error_code", None)
        )
        self.category: HarmCategory | None = (
            category
            if category is not None
            else getattr(error, "category", None)
        )


def harm_category(value: object) -> HarmCategory | None:
    """A known harm category, "other" for an unknown one, None for none."""

    if value is None:
        return None

    for known in HARM_CATEGORIES:
        if value == known:
            return known

    return "other"


def blocked_category(error_code: str | None) -> HarmCategory | None:
    """The category in an AI error code such as "blocked.fraud_scams"."""

    if error_code is None or not error_code.startswith("blocked."):
        return None

    return harm_category(error_code.removeprefix("blocked."))


async def screen_request(
    request_text: str,
    answers: Sequence[Mapping[str, Any]] = (),
) -> tuple[str, ...]:
    """Return safety conditions or reject the request before enqueueing."""

    try:
        analysis = import_module("core.analysis")
        llm = import_module("core.llm")
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="Safety screening service unavailable.",
        ) from exc

    try:
        async with llm.step_deadline("clarify" if answers else "analyze"):
            decision = await analysis.screen_request(
                request_text,
                answers,
            )

        if decision.verdict == "block":
            raise analysis.RequestBlocked(decision)

        if decision.verdict != "allow":
            raise ValueError("Invalid safety decision")

        return tuple(decision.conditions)

    except analysis.RequestBlocked as exc:
        raise ScreeningRejected(
            HTTPException(
                status_code=422,
                detail=exc.user_message,
            ),
            {},
            error_code="request_blocked",
            category=harm_category(getattr(exc, "category", None)),
        ) from exc

    except llm.BudgetExceeded as exc:
        raise HTTPException(
            status_code=429,
            detail="Skill budget exceeded.",
        ) from exc

    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Safety screening service unavailable.",
        ) from exc


def screen_before_job(
    request_text: str,
    answers: Sequence[Mapping[str, Any]] = (),
) -> tuple[str, ...]:
    return asyncio.run(
        screen_request(request_text, answers)
    )


def budgeted_screen(
    pipeline: Any,
    request_text: str,
    answers: Sequence[Mapping[str, Any]] = (),
    *,
    skill_id: str | None = None,
    spent_usd: float = 0.0,
) -> dict[str, Any]:
    """Screen before enqueueing and return the reported usage."""
    from dataclasses import asdict
    from backend.app.services.usage_limits import resolve_skill_budget

    if spent_usd >= resolve_skill_budget():
        raise HTTPException(
            status_code=429,
            detail="Skill budget exceeded.",
        )

    factory = getattr(pipeline, "budget_context", None)

    if factory is None:
        raise HTTPException(
            status_code=503,
            detail="Safety budget context unavailable.",
        )

    try:
        with factory(skill_id, spent_usd) as context:
            try:
                conditions = screen_before_job(
                    request_text, answers
                )
            except HTTPException as exc:
                raise ScreeningRejected(
                    exc,
                    asdict(context.totals),
                ) from exc

            usage = asdict(context.totals)

            if getattr(context, "exhausted", False):
                raise ScreeningRejected(
                    HTTPException(
                        status_code=429,
                        detail="Skill budget exceeded.",
                    ),
                    usage,
                )

        return {
            "conditions": list(conditions),
            "usage": usage,
        }

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Safety screening service unavailable.",
        ) from exc
