"""BE-14: Adapter for the AI-06 request safety contract."""

import asyncio
from collections.abc import Mapping, Sequence
from importlib import import_module
from typing import Any

from fastapi import HTTPException


class ScreeningRejected(HTTPException):
    """A rejected screening with its reported usage."""

    def __init__(
        self,
        error: HTTPException,
        usage: dict[str, Any],
    ) -> None:
        super().__init__(
            status_code=error.status_code,
            detail=error.detail,
            headers=error.headers,
        )
        self.usage = usage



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
        raise HTTPException(
            status_code=422,
            detail=exc.user_message,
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
