from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import (
    EvaluationRun,
    Project,
    SpecVersion,
    User,
)
from backend.app.services.evaluation_access import (
    require_evaluation_spec_access,
)


def list_evaluation_runs(
    db: Session,
    *,
    user: User,
    spec_version_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[EvaluationRun]:
    """Return evaluation runs accessible to the current user."""
    statement = select(EvaluationRun)

    if user.role != "admin":
        statement = (
            statement
            .join(
                SpecVersion,
                EvaluationRun.spec_version_id == SpecVersion.id,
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
            EvaluationRun.spec_version_id == spec_version_id
        )

    statement = (
        statement.order_by(
            EvaluationRun.created_at.desc(),
            EvaluationRun.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )

    return list(db.scalars(statement).all())


def get_evaluation_run(
    db: Session,
    run_id: UUID,
    user: User,
) -> EvaluationRun:
    """Return an evaluation run accessible to the current user."""
    run = db.get(EvaluationRun, run_id)

    if run is None:
        raise HTTPException(
            status_code=404,
            detail="Evaluation run not found.",
        )

    if user.role != "admin":
        if run.spec_version_id is None:
            raise HTTPException(
                status_code=404,
                detail="Evaluation run not found.",
            )

        require_evaluation_spec_access(
            db,
            run.spec_version_id,
            user,
        )

    return run
