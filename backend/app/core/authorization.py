from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.app.db.models import Project, User


def can_access_project(
    project: Project,
    user: User,
) -> bool:
    return (
        user.role == "admin"
        or (
            project.owner_id is not None
            and project.owner_id == user.id
        )
    )


def require_project_access(
    db: Session,
    project_id: UUID,
    user: User,
) -> Project:
    project = db.get(Project, project_id)

    if project is None or not can_access_project(project, user):
        raise HTTPException(
            status_code=404,
            detail="Project not found",
        )

    return project
