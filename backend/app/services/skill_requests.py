import asyncio
import math
from contextlib import nullcontext
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import SkillRequest
from backend.app.services.usage_limits import enforce_user_quota, resolve_skill_budget
from backend.app.pipeline.core_adapter import get_pipeline
from backend.app.pipeline.outcome import StepOutcome
from backend.app.schemas.design_runs import ClarifyingQuestion
from backend.app.schemas.skill_requests import (
    SkillRequestAnswers,
    SkillRequestCreate,
)


def request_budget_context(
    pipeline, request_id=None, spent_usd: float = 0.0
):
    factory = getattr(pipeline, "budget_context", None)

    if factory is None:
        return nullcontext()

    return factory(request_id, spent_usd)


def outcome_cost(outcome: StepOutcome) -> float:
    raw = outcome.usage.get("cost_usd")

    if raw is None:
        return 0.0

    value = float(raw)

    if not math.isfinite(value) or value < 0:
        raise ValueError("Invalid AI usage cost")

    return value


def check_outcome(outcome: StepOutcome) -> None:
    if outcome.error_code == "budget_exceeded":
        raise HTTPException(
            status_code=429,
            detail="Skill budget exceeded. Please start a new request.",
        )

    if outcome.status == "blocked":
        raise HTTPException(
            status_code=422,
            detail="This request cannot be processed",
        )

    if outcome.status == "retry_later":
        raise HTTPException(
            status_code=503,
            detail="Analysis temporarily unavailable",
        )

    if (
        outcome.status not in {"ok", "needs_input"}
        or outcome.value is None
    ):
        raise HTTPException(
            status_code=502,
            detail="Analysis failed",
        )


def create_skill_request(
    db: Session,
    user_id: UUID,
    payload: SkillRequestCreate,
) -> SkillRequest:
    enforce_user_quota(user_id)

    try:
        pipeline = get_pipeline()

        with request_budget_context(pipeline):
            outcome = asyncio.run(
                pipeline.analyze(
                    payload.request,
                    payload.targets,
                )
            )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Analysis service unavailable",
        ) from exc

    check_outcome(outcome)

    analyzed = outcome.value
    if analyzed is None:
        raise HTTPException(
            status_code=502,
            detail="Analysis failed",
        )

    questions = []

    if outcome.status == "needs_input":
        questions = [
            ClarifyingQuestion.model_validate(q).model_dump(
                mode="json"
            )
            for q in analyzed.get("questions", [])
        ]

        if not questions:
            raise HTTPException(
                status_code=502,
                detail="Missing clarification questions",
            )

    item = SkillRequest(
        user_id=user_id,
        request_text=payload.request,
        selected_targets=list(payload.targets),
        status=(
            "needs_input" if questions else "ready"
        ),
        analyzed=analyzed,
        questions=questions,
        answers=[],
        cost_usd=outcome_cost(outcome),
    )

    db.add(item)
    db.commit()
    db.refresh(item)

    return item


def get_skill_request(
    db: Session,
    user_id: UUID,
    request_id: UUID,
    *,
    lock: bool = False,
) -> SkillRequest:
    query = select(SkillRequest).where(
        SkillRequest.id == request_id,
        SkillRequest.user_id == user_id,
    )

    if lock:
        query = query.with_for_update()

    item = db.scalar(query)

    if item is None:
        raise HTTPException(
            status_code=404,
            detail="Skill request not found",
        )

    return item


def submit_answers(
    db: Session,
    user_id: UUID,
    request_id: UUID,
    payload: SkillRequestAnswers,
) -> SkillRequest:
    item = get_skill_request(
        db, user_id, request_id, lock=True
    )

    if item.status != "needs_input":
        raise HTTPException(
            status_code=409,
            detail="Request is not waiting for answers",
        )

    asked = {q["id"] for q in item.questions}
    unknown = sorted(
        {a.question_id for a in payload.answers} - asked
    )

    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown question IDs: {', '.join(unknown)}",
        )

    if item.analyzed is None:
        raise HTTPException(
            status_code=409,
            detail="Request analysis is missing",
        )

    answers = [
        answer.model_dump(mode="json")
        for answer in payload.answers
    ]

    if item.cost_usd >= resolve_skill_budget():
        raise HTTPException(
            status_code=429,
            detail="Skill budget exceeded. Please start a new request.",
        )

    enforce_user_quota(user_id)

    try:
        pipeline = get_pipeline()

        with request_budget_context(
            pipeline, str(item.id), item.cost_usd
        ):
            outcome = asyncio.run(
                pipeline.clarify(item.analyzed, answers)
            )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Clarification service unavailable",
        ) from exc

    item.cost_usd += outcome_cost(outcome)

    # Persist reported usage even when clarification fails.
    if outcome.status != "ok" or outcome.value is None:
        db.commit()

    check_outcome(outcome)

    if outcome.status != "ok":
        raise HTTPException(
            status_code=502,
            detail="Unexpected clarification loop",
        )

    item.answers = answers
    item.analyzed = outcome.value
    item.status = "ready"

    db.commit()
    db.refresh(item)

    return item
