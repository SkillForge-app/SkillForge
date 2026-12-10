from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.app.core.auth_dependencies import require_admin
from backend.app.db.models import OptimizationRun
from backend.app.db.session import get_db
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
    dependencies=[Depends(require_admin)],
)


@router.post(
    "",
    response_model=OptimizationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        404: {"description": "Spec or evaluation not found"},
        409: {"description": "Invalid baseline evaluation"},
        503: {"description": "Optimizer unavailable"},
    },
)
def create_optimization(
    payload: OptimizationRunCreate,
    db: Session = Depends(get_db),
) -> OptimizationRun:
    """Validate and start an optimization job."""

    validate_optimization_request(db, payload)

    raise HTTPException(
        status_code=503,
        detail="Optimization engine is not available.",
    )


@router.get(
    "",
    response_model=list[OptimizationRunResponse],
)
def get_optimizations(
    spec_version_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[OptimizationRun]:
    """List optimization jobs."""

    return list_optimization_runs(
        db,
        spec_version_id=spec_version_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{run_id}",
    response_model=OptimizationRunResponse,
)
def get_optimization(
    run_id: UUID,
    db: Session = Depends(get_db),
) -> OptimizationRun:
    """Track an optimization job."""

    return get_optimization_run(db, run_id)
