from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import (
    EvaluationRun,
    OptimizationRun,
    Project,
    SpecVersion,
    User,
)
from backend.app.schemas.evaluation_results import EvaluationReport
from backend.app.schemas.optimization import OptimizationRunCreate
from backend.app.services.evaluation_access import (
    require_evaluation_spec_access,
)
from backend.app.services.evaluation_service import get_evaluation_run


def validate_optimization_request(
    db: Session,
    payload: OptimizationRunCreate,
    user: User,
) -> EvaluationRun:
    """Validate access and baseline evaluation."""

    spec = require_evaluation_spec_access(
        db,
        payload.spec_version_id,
        user,
    )

    evaluation = get_evaluation_run(
        db,
        payload.evaluation_run_id,
        user,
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

    if evaluation.report_data.get("status") != "completed":
        raise HTTPException(
            status_code=409,
            detail="Evaluation report must be fully completed before optimization.",
        )

    try:
        report = EvaluationReport.model_validate(evaluation.report_data)
    except ValidationError as exc:
        raise HTTPException(
            status_code=409,
            detail="Evaluation report is incompatible with the AI-16 contract.",
        ) from exc

    if report.metrics.n == 0 or report.metrics.completed != report.metrics.n:
        raise HTTPException(
            status_code=409,
            detail="Evaluation must contain fully completed benchmark results.",
        )

    if (
        not evaluation.instructions_hash
        or report.instructions_hash != evaluation.instructions_hash
        or report.skill_instructions_sha256 != evaluation.instructions_hash
    ):
        raise HTTPException(
            status_code=409,
            detail="Evaluation instructions hash is missing or inconsistent.",
        )

    if report.live != evaluation.live:
        raise HTTPException(
            status_code=409,
            detail="Evaluation execution mode is inconsistent.",
        )

    return evaluation


def list_optimization_runs(
    db: Session,
    *,
    user: User,
    spec_version_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[OptimizationRun]:
    """Return optimization runs accessible to the current user."""

    statement = select(OptimizationRun)

    if user.role != "admin":
        statement = (
            statement
            .join(
                SpecVersion,
                OptimizationRun.spec_version_id == SpecVersion.id,
            )
            .join(
                Project,
                SpecVersion.project_id == Project.id,
            )
            .where(Project.owner_id == user.id)
        )

    if spec_version_id is not None:
        require_evaluation_spec_access(db, spec_version_id, user)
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
    user: User,
) -> OptimizationRun:
    """Return an optimization run accessible to the current user."""

    run = db.get(OptimizationRun, run_id)

    if run is None:
        raise HTTPException(
            status_code=404,
            detail="Optimization run not found.",
        )

    require_evaluation_spec_access(
        db,
        run.spec_version_id,
        user,
    )

    return run
