"""BE-14: Official AI-06 SkillSpec safety contract."""

import asyncio
from collections.abc import Collection
from dataclasses import asdict
from importlib import import_module
from typing import Any

from fastapi import HTTPException

from backend.app.pipeline.core_adapter import get_pipeline
from backend.app.pipeline.safety_adapter import ScreeningRejected
from backend.app.services.usage_limits import resolve_skill_budget


async def screen_manual_spec(
    spec_data: dict[str, Any],
    existing_names: Collection[str] = (),
) -> tuple[str, ...]:
    try:
        analysis = import_module("core.analysis")
        llm = import_module("core.llm")
    except ImportError as exc:
        raise HTTPException(
            503,
            detail={
                "code": "provider_unavailable",
                "message": "Safety screening unavailable.",
            },
        ) from exc

    try:
        decision = await analysis.screen_spec(
            spec_data,
            existing_names=existing_names,
        )

        if decision.verdict != "allow":
            raise ValueError("Invalid safety clearance")

        return tuple(decision.conditions)

    except analysis.SpecRejected as exc:
        raise HTTPException(
            422,
            detail={
                "code": exc.code,
                "message": exc.user_message,
                "issues": [
                    {
                        "path": issue.path,
                        "code": issue.code,
                        "message": issue.message,
                    }
                    for issue in exc.issues
                ],
            },
        ) from exc

    except analysis.RequestBlocked as exc:
        raise HTTPException(
            422,
            detail={
                "code": f"blocked.{exc.category}",
                "message": exc.user_message,
            },
        ) from exc

    except llm.DeadlineExceeded as exc:
        raise HTTPException(
            503,
            detail={
                "code": "deadline_exceeded",
                "message": "Try again later.",
            },
        ) from exc

    except llm.BudgetExceeded as exc:
        raise HTTPException(
            429,
            detail={
                "code": "budget_exceeded",
                "message": "Skill budget exceeded.",
            },
        ) from exc

    except Exception as exc:
        raise HTTPException(
            503,
            detail={
                "code": "provider_unavailable",
                "message": "Try again later.",
            },
        ) from exc


def ensure_manual_spec_safe(
    spec_data: dict[str, Any],
    *,
    existing_names: Collection[str] = (),
    skill_id: str | None = None,
    spent_usd: float = 0.0,
) -> dict[str, Any]:
    if spent_usd >= resolve_skill_budget():
        raise HTTPException(
            429,
            detail={
                "code": "budget_exceeded",
                "message": "Skill budget exceeded.",
            },
        )

    try:
        pipeline = get_pipeline()
        factory = getattr(pipeline, "budget_context", None)

        if factory is None:
            raise RuntimeError("Budget context unavailable")

        with factory(skill_id, spent_usd) as context:
            try:
                conditions = asyncio.run(
                    screen_manual_spec(
                        spec_data,
                        existing_names,
                    )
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
                        429,
                        detail={
                            "code": "budget_exceeded",
                            "message": "Skill budget exceeded.",
                        },
                    ),
                    usage,
                )

            if conditions:
                raise ScreeningRejected(
                    HTTPException(
                        422,
                        detail={
                            "code": "safety_review_required",
                            "message": "Additional safety review required.",
                            "conditions": list(conditions),
                        },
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
            503,
            detail={
                "code": "provider_unavailable",
                "message": "Safety screening unavailable.",
            },
        ) from exc
