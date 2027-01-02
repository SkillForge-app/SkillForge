"""P1-8: admin-only lists of users, skills, blocked attempts and takedowns."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.core.auth_dependencies import require_admin
from backend.app.db.models import User
from backend.app.db.session import get_db
from backend.app.schemas.admin import (
    AdminBlockedAttemptPage,
    AdminRoleUpdate,
    AdminSkillFilter,
    AdminSkillPage,
    AdminTakedownPage,
    AdminUserItem,
    AdminUserPage,
)
from backend.app.schemas.common import (
    CodedErrorResponse,
    ErrorResponse,
    ValidationErrorResponse,
)
from backend.app.services.admin import (
    list_blocked_attempts,
    list_skills,
    list_takedowns,
    list_users,
    set_user_role,
    user_item,
)

router = APIRouter(
    prefix="/api/v1/admin",
    tags=["Admin"],
    dependencies=[Depends(require_admin)],
    responses={
        401: {"model": ErrorResponse, "description": "Not signed in"},
        403: {"model": ErrorResponse, "description": "Admin access required"},
        422: {
            "model": ValidationErrorResponse,
            "description": "Invalid parameters",
        },
    },
)

LIMIT = Query(20, ge=1, le=100)
OFFSET = Query(0, ge=0)


@router.get("/users", response_model=AdminUserPage)
def admin_users(
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: Session = Depends(get_db),
) -> AdminUserPage:
    items, total = list_users(db, limit, offset)
    return AdminUserPage(items=items, total=total, limit=limit, offset=offset)


@router.post(
    "/users/{user_id}/role",
    response_model=AdminUserItem,
    responses={
        404: {"model": ErrorResponse, "description": "User not found"},
        409: {
            "model": CodedErrorResponse,
            "description": (
                "error_code cannot_change_own_role (you cannot change your "
                "own role) or last_admin_required (the change would leave no "
                "active administrator)"
            ),
        },
    },
)
def admin_set_role(
    user_id: UUID,
    payload: AdminRoleUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> AdminUserItem:
    user = set_user_role(db, admin, user_id, payload.role)
    return user_item(db, user)


@router.get("/skills", response_model=AdminSkillPage)
def admin_skills(
    status: AdminSkillFilter = Query(
        "all",
        description=(
            "published, taken_down, or all (both). Drafts are never listed."
        ),
    ),
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: Session = Depends(get_db),
) -> AdminSkillPage:
    items, total = list_skills(db, status, limit, offset)
    return AdminSkillPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/blocked-attempts", response_model=AdminBlockedAttemptPage)
def admin_blocked_attempts(
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: Session = Depends(get_db),
) -> AdminBlockedAttemptPage:
    items, total = list_blocked_attempts(db, limit, offset)
    return AdminBlockedAttemptPage(
        items=items, total=total, limit=limit, offset=offset
    )


@router.get("/takedowns", response_model=AdminTakedownPage)
def admin_takedowns(
    limit: int = LIMIT,
    offset: int = OFFSET,
    db: Session = Depends(get_db),
) -> AdminTakedownPage:
    items, total = list_takedowns(db, limit, offset)
    return AdminTakedownPage(
        items=items, total=total, limit=limit, offset=offset
    )
