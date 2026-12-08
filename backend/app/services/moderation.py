"""BE-14: Administrative skill takedown."""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import Skill, User


def takedown_skill(
    db: Session,
    skill_id: UUID,
    admin: User,
    reason: str,
) -> Skill:
    if admin.role != "admin" or not admin.is_active:
        raise HTTPException(
            403, "Admin access required"
        )

    reason = reason.strip()

    if not reason or len(reason) > 1000:
        raise HTTPException(
            422, "Invalid takedown reason"
        )

    skill = db.scalar(
        select(Skill)
        .where(Skill.id == skill_id)
        .with_for_update()
    )

    if skill is None:
        raise HTTPException(
            404, "Skill not found"
        )

    if skill.taken_down_at is not None:
        return skill

    skill.is_public = False
    skill.taken_down_at = datetime.now(timezone.utc)
    skill.taken_down_by = admin.id
    skill.takedown_reason = reason

    db.commit()
    db.refresh(skill)

    return skill
