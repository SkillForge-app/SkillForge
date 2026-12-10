from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import EvaluationRun


def list_evaluation_runs(
    db: Session,
    *,
    spec_version_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[EvaluationRun]:
    """Return paginated evaluation runs."""
    statement = select(EvaluationRun)

    if spec_version_id is not None:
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
