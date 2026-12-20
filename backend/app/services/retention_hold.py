"""Administrative retention hold management."""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import Skill, User
from backend.app.services.moderation_blocklist import (
    lock_moderation_transaction,
)


def set_retention_hold(
    db: Session,
    skill_id: UUID,
    admin: User,
    *,
    retention_hold: bool,
    reason: str | None = None,
) -> Skill:
    """Set or clear an administrative retention hold."""
    if admin.role != "admin" or not admin.is_active:
        raise HTTPException(403, "Admin access required")

    reason = reason.strip() if reason else None
    reason = reason or None

    if reason is not None and len(reason) > 1000:
        raise HTTPException(422, "Invalid retention hold reason")

    if not retention_hold and reason is not None:
        raise HTTPException(422, "Cannot set a reason when clearing hold")

    lock_moderation_transaction(db)

    skill = db.scalar(
        select(Skill)
        .where(Skill.id == skill_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if skill is None:
        raise HTTPException(404, "Skill not found")

    skill.retention_hold = retention_hold
    skill.retention_hold_reason = reason if retention_hold else None

    db.flush()

    return skill
