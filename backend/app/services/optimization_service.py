from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import (
    EvaluationRun,
    OptimizationRun,
    SpecVersion,
)
from backend.app.schemas.optimization import OptimizationRunCreate


def validate_optimization_request(
    db: Session,
    payload: OptimizationRunCreate,
) -> EvaluationRun:
    """Validate the baseline specification and evaluation."""

    spec = db.get(SpecVersion, payload.spec_version_id)

    if spec is None:
        raise HTTPException(
            status_code=404,
            detail="Spec version not found.",
        )

    evaluation = db.get(
        EvaluationRun,
        payload.evaluation_run_id,
    )

    if evaluation is None:
        raise HTTPException(
            status_code=404,
            detail="Evaluation run not found.",
        )

    if evaluation.spec_version_id != spec.id:
        raise HTTPException(
            status_code=409,
            detail="Evaluation does not belong to this spec version.",
        )

    if evaluation.status != "completed":
        raise HTTPException(
            status_code=409,
            detail="Evaluation must be completed before optimization.",
        )

    if not evaluation.report_data:
        raise HTTPException(
            status_code=409,
            detail="Evaluation report is unavailable.",
        )

    return evaluation


def list_optimization_runs(
    db: Session,
    *,
    spec_version_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[OptimizationRun]:
    """Return paginated optimization runs."""

    statement = select(OptimizationRun)

    if spec_version_id is not None:
        statement = statement.where(
            OptimizationRun.spec_version_id == spec_version_id
        )

    statement = (
        statement.order_by(
            OptimizationRun.created_at.desc(),
            OptimizationRun.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )

    return list(db.scalars(statement).all())


def get_optimization_run(
    db: Session,
    run_id: UUID,
) -> OptimizationRun:
    """Return an optimization run by ID."""

    run = db.get(OptimizationRun, run_id)

    if run is None:
        raise HTTPException(
            status_code=404,
            detail="Optimization run not found.",
        )

    return run
