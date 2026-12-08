"""BE-14: Administrative skill takedown."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from backend.app.db.models import Skill, SkillVersion, User
from backend.app.schemas.moderation_ledger import TakedownLedgerEvent
from backend.app.services.moderation_ledger_storage import LedgerStorage
from backend.app.services.moderation_blocklist import fingerprint_spec
from backend.app.services.moderation_blocklist import (
    block_skill_packages,
    block_spec,
    lock_moderation_transaction,
)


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

    lock_moderation_transaction(db)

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

    versions = db.scalars(
        select(SkillVersion)
        .where(SkillVersion.skill_id == skill.id)
    ).all()

    checksums = db.execute(
        text("""
            SELECT p.checksum
            FROM packages p
            JOIN skill_versions v
              ON v.id = p.skill_version_id
            WHERE v.skill_id = :skill_id
        """),
        {"skill_id": skill.id},
    ).scalars().all()

    event = TakedownLedgerEvent(
        event_id=uuid4(),
        skill_id=skill.id,
        admin_id=admin.id,
        reason=reason,
        created_at=datetime.now(timezone.utc),
        spec_fingerprints=tuple(sorted({
            fingerprint_spec(version.spec_data)
            for version in versions
        })),
        package_checksums=tuple(sorted(set(checksums))),
    )

    try:
        LedgerStorage.from_env().append(event)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="Moderation ledger unavailable.",
        ) from None

    for version in versions:
        block_spec(db, skill.id, version.spec_data)

    block_skill_packages(db, skill.id)

    skill.is_public = False
    skill.taken_down_at = event.created_at
    skill.taken_down_by = admin.id
    skill.takedown_reason = reason

    try:
        db.execute(
            text("""
                INSERT INTO moderation_audit_log (
                    id, skill_id, admin_id,
                    action, reason, created_at
                )
                VALUES (
                    :event_id, :skill_id, :admin_id,
                    'takedown', :reason, :created_at
                )
            """),
            {
                "event_id": event.event_id,
                "skill_id": event.skill_id,
                "admin_id": event.admin_id,
                "reason": event.reason,
                "created_at": event.created_at,
            },
        )

        db.commit()

    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail="Takedown requires ledger reconciliation.",
        ) from None

    db.refresh(skill)

    return skill
