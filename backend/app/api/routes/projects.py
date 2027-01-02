import logging
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.app.core.auth_dependencies import get_current_user
from backend.app.core.authorization import require_project_access
from backend.app.db.models import Project, User
from backend.app.db.session import get_db
from backend.app.schemas.common import (
    CodedErrorResponse,
    ErrorResponse,
    ValidationErrorResponse,
)
from backend.app.schemas.projects import (
    ProjectCreate,
    ProjectResponse,
    ProjectUpdate,
)
from backend.app.services.project_deletion import (
    delete_project_rows,
    ensure_not_busy,
    lock_project,
    set_lock_timeout,
)
from backend.app.services.storage_purge import purge_storage

logger = logging.getLogger(__name__)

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
            "model": CodedErrorResponse,
            "description": (
                "error_code project_busy: a design run, compilation job or "
                "evaluation run is queued or running"
            ),
        },
    },
)
def delete_project(
    project_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    """P2-6: delete the project with its design runs, spec versions,
    compilations, packages, repositories and evaluation runs.

    Files (package objects, artifact folders) are removed right after the
    commit; any that fail stay queued for the storage purge command.
    """
    require_project_access(db, project_id, user)

    try:
        set_lock_timeout(db)
        project = lock_project(db, project_id)

        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")

        ensure_not_busy(db, project_id)
        deletion = delete_project_rows(db, project)
        db.commit()
    except Exception:
        db.rollback()
        raise

    logger.info(
        "Project deleted: project_id=%s by=%s counts=%s",
        project_id,
        user.id,
        deletion.counts,
    )

    purge_storage(db, deletion.storage_ids)
