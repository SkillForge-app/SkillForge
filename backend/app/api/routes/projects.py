from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.auth_dependencies import get_current_user
from backend.app.core.authorization import require_project_access
from backend.app.db.models import Project, User
from backend.app.db.session import get_db
from backend.app.schemas.common import (
    ErrorResponse,
    ValidationErrorResponse,
)
from backend.app.schemas.projects import (
    ProjectCreate,
    ProjectResponse,
    ProjectUpdate,
)

router = APIRouter(
    prefix="/api/v1/projects",
    tags=["Projects"],
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Authentication required",
        },
    },
)


@router.post(
    "",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Project:
    project = Project(
        name=payload.name,
        description=payload.description,
        owner_id=user.id,
    )

    db.add(project)

    try:
        db.commit()
        db.refresh(project)
    except Exception:
        db.rollback()
        raise

    return project


@router.get(
    "",
    response_model=list[ProjectResponse],
    responses={
        403: {
            "model": ErrorResponse,
            "description": "scope=all requires an administrator",
        },
        422: {
            "model": ValidationErrorResponse,
            "description": "Invalid scope",
        },
    },
)
def list_projects(
    scope: Literal["mine", "all"] = Query(
        "mine",
        description=(
            "mine (default): only the caller's own projects, also for administrators. "
            "all: every user's projects; administrators only."
        ),
    ),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[Project]:
    query = db.query(Project)

    if scope == "all":
        if user.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrator access required for scope=all",
            )
    else:
        query = query.filter(Project.owner_id == user.id)

    return query.order_by(Project.created_at.desc()).all()


@router.get(
    "/{project_id}",
    response_model=ProjectResponse,
    responses={
        404: {
            "model": ErrorResponse,
            "description": "Project not found",
        },
    },
)
def get_project(
    project_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Project:
    return require_project_access(db, project_id, user)


@router.patch(
    "/{project_id}",
    response_model=ProjectResponse,
    responses={
        404: {
            "model": ErrorResponse,
            "description": "Project not found",
        },
        422: {
            "model": ValidationErrorResponse,
            "description": "Invalid project update",
        },
    },
)
def update_project(
    project_id: UUID,
    payload: ProjectUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Project:
    project = require_project_access(db, project_id, user)

    changes = payload.model_dump(exclude_unset=True)

    if "name" in changes and changes["name"] is None:
        raise HTTPException(
            status_code=422,
            detail="Project name cannot be null",
        )

    for field in ("name", "description"):
        if field in changes:
            setattr(project, field, changes[field])

    try:
        db.commit()
        db.refresh(project)
    except Exception:
        db.rollback()
        raise

    return project


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {
            "model": ErrorResponse,
            "description": "Project not found",
        },
        409: {
            "model": ErrorResponse,
            "description": "Project has related records",
        },
    },
)
def delete_project(
    project_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    project = require_project_access(db, project_id, user)

    db.delete(project)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Cannot delete project with related records",
        ) from None
