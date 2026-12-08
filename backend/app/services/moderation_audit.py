"""BE-14: Internal administrative moderation audit."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session


def record_takedown(
    db: Session,
    skill_id: UUID,
    admin_id: UUID,
    reason: str,
) -> None:
    db.execute(
        text("""
            INSERT INTO moderation_audit_log (
                skill_id,
                admin_id,
                action,
                reason
            )
            VALUES (
                :skill_id,
                :admin_id,
                'takedown',
                :reason
            )
        """),
        {
            "skill_id": skill_id,
            "admin_id": admin_id,
            "reason": reason,
        },
    )
