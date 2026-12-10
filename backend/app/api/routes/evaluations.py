from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.app.api.routes.benchmark import create_benchmark_run
from backend.app.core.auth_dependencies import get_current_user, require_admin
from backend.app.db.models import EvaluationRun, User
from backend.app.db.session import get_db
from backend.app.schemas.evaluation import (
    EvaluationRunCreate,
    EvaluationRunResponse,
)
from backend.app.services.evaluation_service import list_evaluation_runs

router = APIRouter(
    prefix="/api/v1/evaluations",
    tags=["Evaluations"],
    dependencies=[Depends(require_admin)],
)


@router.post(
    "",
    response_model=EvaluationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_evaluation(
    payload: EvaluationRunCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    admin: User = Depends(require_admin),
) -> EvaluationRun:
    """Queue a new evaluation using the existing benchmark pipeline."""
    run = create_benchmark_run(
        payload=payload,
        db=db,
        user=user,
        _admin=admin,
    )
    return run


@router.get("", response_model=list[EvaluationRunResponse])
def get_evaluations(
    spec_version_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[EvaluationRun]:
    return list_evaluation_runs(
        db,
        spec_version_id=spec_version_id,
        limit=limit,
        offset=offset,
    )


@router.get("/{run_id}", response_model=EvaluationRunResponse)
def get_evaluation(
    run_id: UUID,
    db: Session = Depends(get_db),
) -> EvaluationRun:
    run = db.get(EvaluationRun, run_id)

    if run is None:
        raise HTTPException(
            status_code=404,
            detail="Evaluation run not found.",
        )

    return run

