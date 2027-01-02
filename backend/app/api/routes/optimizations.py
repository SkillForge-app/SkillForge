from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.app.core.auth_dependencies import get_current_user
from backend.app.db.models import OptimizationRun, User
from backend.app.db.session import get_db
from backend.app.services.usage_limits import enforce_user_quota
from backend.app.schemas.common import ErrorResponse
from backend.app.schemas.optimization import (
    OptimizationRunCreate,
    OptimizationRunResponse,
)
from backend.app.services.optimization_service import (
    get_optimization_run,
    list_optimization_runs,
    validate_optimization_request,
)

router = APIRouter(
    prefix="/api/v1/optimizations",
    tags=["Optimizations"],
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Authentication required",
        },
    },
)


@router.post(
    "",
    response_model=OptimizationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        404: {
            "model": ErrorResponse,
            "description": "Spec or evaluation not found or inaccessible",
        },
        409: {
            "model": ErrorResponse,
            "description": "Invalid baseline evaluation or unsupported live mode",
        },
        429: {
            "model": ErrorResponse,
            "description": "Usage quota exceeded",
            "headers": {
                "Retry-After": {"schema": {"type": "integer"}},
            },
        },
        503: {
            "model": ErrorResponse,
            "description": "Optimizer, quota service or queue unavailable",
        },
    },
)
def create_optimization(
    payload: OptimizationRunCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> OptimizationRun:
    """Validate and start an optimization job."""

    from datetime import datetime, timezone

    from backend.app.core.config import settings
    from backend.app.core.trace_context import capture_trace_context
    from backend.app.pipeline.optimization_adapter import (
        optimizer_available,
    )
    from backend.app.queues import skills_queue
    from backend.app.services.queue_failure import handle_queue_failure

    evaluation = validate_optimization_request(db, payload, user)

    if (
        not settings.OPTIMIZATION_ENABLED
        or not optimizer_available()
    ):
        raise HTTPException(
            status_code=503,
            detail="Optimization engine is not available.",
        )

    if evaluation.live:
        raise HTTPException(
            status_code=409,
            detail="Live optimization is not enabled.",
        )

    enforce_user_quota(user.id)

    run = OptimizationRun(
        spec_version_id=payload.spec_version_id,
        evaluation_run_id=payload.evaluation_run_id,
        status="queued",
        config={"mode": "fake"},
    )

    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        skills_queue.enqueue(
            "backend.app.optimization_worker.run_optimization_job",
            str(run.id),
            job_timeout=settings.OPTIMIZATION_JOB_TIMEOUT_SECONDS,
            on_failure=handle_queue_failure,
            meta={"trace_context": capture_trace_context()},
        )
    except Exception as exc:
        run.status = "failed"
        run.error_message = (
            "queue_unavailable: Optimization queue is unavailable."
        )
        run.completed_at = datetime.now(timezone.utc)
        db.commit()

        raise HTTPException(
            status_code=503,
            detail="Optimization queue is unavailable.",
        ) from exc

    return run


@router.get(
    "",
    response_model=list[OptimizationRunResponse],
    responses={
        404: {"model": ErrorResponse, "description": "Spec version not found or inaccessible"},
    },
)
def get_optimizations(
    spec_version_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[OptimizationRun]:
    """List optimization jobs."""

    return list_optimization_runs(
        db,
        user=user,
        spec_version_id=spec_version_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{run_id}",
    response_model=OptimizationRunResponse,
    responses={
        404: {"model": ErrorResponse, "description": "Optimization not found or inaccessible"},
    },
)
def get_optimization(
    run_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> OptimizationRun:
    """Track an optimization job."""

    return get_optimization_run(db, run_id, user)
