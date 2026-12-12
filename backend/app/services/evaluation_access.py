from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.app.core.authorization import require_project_access
from backend.app.db.models import SpecVersion, User


def require_evaluation_spec_access(
    db: Session,
    spec_version_id: UUID,
    user: User,
) -> SpecVersion:
    """Allow access only to the project owner or an administrator."""
    spec = db.get(SpecVersion, spec_version_id)

    if spec is None:
        raise HTTPException(
            status_code=404,
            detail="Spec version not found.",
        )

    require_project_access(db, spec.project_id, user)

    return spec
