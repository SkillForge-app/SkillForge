from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.routes.benchmark import queue_benchmark_run
from backend.app.core.auth_dependencies import get_current_user
from backend.app.db.models import EvaluationRun, EvaluationTask, User
from backend.app.db.session import get_db
from backend.app.schemas.common import ErrorResponse, ValidationErrorResponse
from backend.app.schemas.safety import SafetyErrorResponse
from backend.app.schemas.evaluation import (
    EvaluationRunCreate,
    EvaluationRunResponse,
    EvaluationTaskResponse,
)
from backend.app.services.evaluation_access import (
    require_evaluation_spec_access,
)
from backend.app.services.evaluation_service import (
    get_evaluation_run,
    list_evaluation_runs,
)

router = APIRouter(
    prefix="/api/v1/evaluations",
    tags=["Evaluations"],
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Authentication required",
        },
    },
)


@router.post(
    "",
    response_model=EvaluationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        403: {
            "model": ErrorResponse,
            "description": "Live mode or custom configuration requires admin access",
        },
        404: {
            "model": ErrorResponse,
            "description": "Resource not found or inaccessible",
        },
        409: {
            "model": ErrorResponse,
            "description": "Skill content is under moderation",
        },
        422: {
            "model": SafetyErrorResponse | ErrorResponse | ValidationErrorResponse,
            "description": "Invalid request, configuration or safety rejection",
        },
        429: {
            "model": SafetyErrorResponse | ErrorResponse,
            "description": "Budget or usage quota exceeded",
            "headers": {
                "Retry-After": {"schema": {"type": "integer"}},
            },
        },
        503: {
            "model": SafetyErrorResponse | ErrorResponse,
            "description": "Safety provider or worker queue unavailable",
        },
    },
)
def create_evaluation(
    payload: EvaluationRunCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> EvaluationRun:
    """Queue an evaluation for an accessible project."""

    require_evaluation_spec_access(
        db,
        payload.spec_version_id,
        user,
    )

    if user.role != "admin":
        if payload.live:
            raise HTTPException(
                status_code=403,
                detail="Live evaluation requires admin access.",
            )

        if payload.experiment_id is not None or payload.config:
            raise HTTPException(
                status_code=403,
                detail="Custom benchmark configuration requires admin access.",
            )

    return queue_benchmark_run(
        payload=payload,
        db=db,
        user=user,
    )


@router.get(
    "",
    response_model=list[EvaluationRunResponse],
    responses={
        404: {"model": ErrorResponse, "description": "Spec version not found or inaccessible"},
    },
)
def get_evaluations(
    spec_version_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[EvaluationRun]:
    """List evaluations accessible to the current user."""

    return list_evaluation_runs(
        db,
        user=user,
        spec_version_id=spec_version_id,
        limit=limit,
        offset=offset,
    )


@router.get("/tasks", response_model=list[EvaluationTaskResponse])
def get_evaluation_tasks(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[EvaluationTask]:
    """List reusable evaluation task metadata."""

    statement = (
        select(EvaluationTask)
        .order_by(
            EvaluationTask.created_at.desc(),
            EvaluationTask.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )

    return list(db.scalars(statement).all())


@router.get(
    "/{run_id}",
    response_model=EvaluationRunResponse,
    responses={
        404: {"model": ErrorResponse, "description": "Evaluation not found or inaccessible"},
    },
)
def get_evaluation(
    run_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> EvaluationRun:
    """Track an accessible evaluation run."""

    return get_evaluation_run(db, run_id, user)
