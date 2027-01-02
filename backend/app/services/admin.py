"""P1-8: admin lists and the admin role switch."""

import logging
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Select, func, or_, select, text
from sqlalchemy.orm import Session

from backend.app.api.coded_errors import CodedHTTPException
from backend.app.db.models import Project, SafetyBlockLog, Skill, User
from backend.app.schemas.admin import (
    AdminBlockedAttemptItem,
    AdminSkillFilter,
    AdminSkillItem,
    AdminTakedownItem,
    AdminUserItem,
)
from backend.app.schemas.auth import UserRole

logger = logging.getLogger(__name__)

# The same key the first-admin bootstrap takes (backend/app/admin.py), so a
# role change and a bootstrap never count administrators at the same time.
ADMIN_ROLE_LOCK_KEY = 742019004

CANNOT_CHANGE_OWN_ROLE = "You cannot change your own role"
LAST_ADMIN_REQUIRED = "At least one active administrator is required"


def _total(db: Session, query: Select) -> int:
    return db.scalar(
        select(func.count()).select_from(query.order_by(None).subquery())
    ) or 0


def list_users(
    db: Session, limit: int, offset: int
) -> tuple[list[AdminUserItem], int]:
    project_count = (
        select(func.count(Project.id))
        .where(Project.owner_id == User.id)
        .correlate(User)
        .scalar_subquery()
    )
    total = db.scalar(select(func.count()).select_from(User)) or 0
    rows = db.execute(
        select(User, project_count.label("project_count"))
        .order_by(User.created_at.desc(), User.id)
        .limit(limit)
        .offset(offset)
    ).all()

    return [_user_item(user, count) for user, count in rows], total


def _user_item(user: User, project_count: int) -> AdminUserItem:
    return AdminUserItem.model_validate({
        "id": user.id,
        "email": user.email,
        "role": user.role,
        "is_active": user.is_active,
        "created_at": user.created_at,
        "project_count": project_count,
    })


def user_item(db: Session, user: User) -> AdminUserItem:
    count = db.scalar(
        select(func.count(Project.id)).where(Project.owner_id == user.id)
    ) or 0

    return _user_item(user, count)


def skill_item(skill: Skill, owner_email: str | None) -> AdminSkillItem:
    """A skill with no owner account shows as author_deleted."""

    author_deleted = owner_email is None

    return AdminSkillItem(
        id=skill.id,
        name=skill.name,
        status="taken_down" if skill.taken_down_at is not None else "published",
        owner_id=None if author_deleted else skill.user_id,
        owner_email=owner_email,
        author_deleted=author_deleted,
        created_at=skill.created_at,
        taken_down_at=skill.taken_down_at,
        takedown_reason=skill.takedown_reason,
    )


def list_skills(
    db: Session, status: AdminSkillFilter, limit: int, offset: int
) -> tuple[list[AdminSkillItem], int]:
    published = Skill.is_public.is_(True)
    taken_down = Skill.taken_down_at.is_not(None)
    condition = {
        "published": published,
        "taken_down": taken_down,
        "all": or_(published, taken_down),
    }[status]

    query = (
        select(Skill, User.email)
        .outerjoin(User, User.id == Skill.user_id)
        .where(condition)
        .order_by(Skill.created_at.desc(), Skill.id)
    )
    rows = db.execute(query.limit(limit).offset(offset)).all()

    return [skill_item(skill, email) for skill, email in rows], _total(db, query)


def list_blocked_attempts(
    db: Session, limit: int, offset: int
) -> tuple[list[AdminBlockedAttemptItem], int]:
    query = (
        select(SafetyBlockLog, User.email)
        .outerjoin(User, User.id == SafetyBlockLog.user_id)
        .order_by(SafetyBlockLog.created_at.desc(), SafetyBlockLog.id)
    )
    rows = db.execute(query.limit(limit).offset(offset)).all()

    return [
        AdminBlockedAttemptItem.model_validate({
            "id": row.id,
            "created_at": row.created_at,
            "user_id": row.user_id,
            "user_email": email,
            "project_id": row.project_id,
            "design_run_id": row.design_run_id,
            "stage": row.stage,
            "error_code": row.error_code,
            "category": row.category,
            "calls": row.calls,
            "input_tokens": row.input_tokens,
            "output_tokens": row.output_tokens,
            "cost_usd": row.cost_usd,
        })
        for row, email in rows
    ], _total(db, query)


def list_takedowns(
    db: Session, limit: int, offset: int
) -> tuple[list[AdminTakedownItem], int]:
    total = db.scalar(
        text(
            "SELECT count(*) FROM moderation_audit_log "
            "WHERE action = 'takedown'"
        )
    ) or 0
    rows = db.execute(
        text("""
            SELECT m.id, m.skill_id, s.name AS skill_name,
                   m.admin_id, u.email AS admin_email,
                   m.reason, m.created_at
            FROM moderation_audit_log m
            LEFT JOIN skills s ON s.id = m.skill_id
            LEFT JOIN users u ON u.id = m.admin_id
            WHERE m.action = 'takedown'
            ORDER BY m.created_at DESC, m.id
            LIMIT :limit OFFSET :offset
        """),
        {"limit": limit, "offset": offset},
    ).mappings().all()

    return [AdminTakedownItem(**row) for row in rows], total


def ensure_another_active_admin(db: Session, target: User) -> None:
    """Refuse to demote the only active administrator."""

    others = db.scalar(
        select(func.count())
        .select_from(User)
        .where(
            User.role == "admin",
            User.is_active.is_(True),
            User.id != target.id,
        )
    ) or 0

    if others == 0:
        raise CodedHTTPException(
            status_code=409,
            detail=LAST_ADMIN_REQUIRED,
            error_code="last_admin_required",
        )


def set_user_role(
    db: Session, actor: User, user_id: UUID, role: UserRole
) -> User:
    db.execute(
        text("SELECT pg_advisory_xact_lock(:key)"),
        {"key": ADMIN_ROLE_LOCK_KEY},
    )

    # require_admin ran before the lock; another admin may have demoted the
    # actor since, so check again while holding it.
    actor_row = db.execute(
        select(User.role, User.is_active).where(User.id == actor.id)
    ).one_or_none()

    if actor_row is None or actor_row.role != "admin" or not actor_row.is_active:
        db.rollback()
        raise HTTPException(status_code=403, detail="Admin access required")

    target = db.scalar(
        select(User).where(User.id == user_id).with_for_update()
    )

    if target is None:
        db.rollback()
        raise HTTPException(status_code=404, detail="User not found")

    if target.role == role:
        db.rollback()
        return target

    if target.id == actor.id:
        db.rollback()
        raise CodedHTTPException(
            status_code=409,
            detail=CANNOT_CHANGE_OWN_ROLE,
            error_code="cannot_change_own_role",
        )

    if target.role == "admin":
        try:
            ensure_another_active_admin(db, target)
        except HTTPException:
            db.rollback()
            raise

    old_role = target.role
    target.role = role
    db.commit()
    db.refresh(target)

    logger.info(
        "Admin role change: actor=%s target=%s old_role=%s new_role=%s",
        actor.id,
        target.id,
        old_role,
        role,
    )

    return target
