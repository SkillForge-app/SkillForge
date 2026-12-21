"""Backend-owned package retention lifecycle."""

import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import Package, Skill, SkillVersion
from backend.app.services.moderation_blocklist import (
    lock_moderation_transaction,
)
from backend.app.services.package_storage import PackageStorage
from backend.app.services.retention import (
    RegistryPackage,
    VersionMetadata,
    verified_candidates,
)


logger = logging.getLogger(__name__)

TAKEDOWN_RETENTION_PERIOD = timedelta(days=30)


def takedown_retention_eligible(
    taken_down_at: datetime | None,
    *,
    appeal_open: bool | None,
    now: datetime,
) -> bool:
    """Require an expired retention period and verified appeal clearance."""
    if taken_down_at is None or appeal_open is not False:
        return False

    if taken_down_at.utcoffset() is None or now.utcoffset() is None:
        return False

    return now - taken_down_at >= TAKEDOWN_RETENTION_PERIOD


def mark_pending_deletion(db: Session) -> list[str]:
    """Mark verified retention candidates without deleting objects."""

    lock_moderation_transaction(db)

    now = datetime.now(timezone.utc)

    skills = list(
        db.scalars(
            select(Skill)
            .order_by(Skill.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )

    taken_down_skill_ids = {
        skill.id
        for skill in skills
        if skill.taken_down_at is not None
    }

    held_skill_ids = {
        skill.id for skill in skills
        if skill.retention_hold
    }

    eligible_takedown_ids = {
        skill.id for skill in skills
        if takedown_retention_eligible(
            skill.taken_down_at,
            # A cleared administrative hold does not verify appeal clearance.
            appeal_open=True if skill.retention_hold else None,
            now=now,
        )
    }

    excluded_skill_ids = taken_down_skill_ids | held_skill_ids

    versions = list(
        db.scalars(
            select(SkillVersion)
            .order_by(SkillVersion.id)
            .with_for_update()
        )
    )

    packages = list(
        db.scalars(
            select(Package)
            .order_by(Package.id)
            .with_for_update()
        )
    )

    version_map = {
        version.id: version
        for version in versions
    }

    metadata = [
        VersionMetadata(
            skill_id=version.skill_id,
            version=version.version_number,
            successful=version.retention_successful,
            in_use=version.retention_in_use,
        )
        for version in versions
    ]

    records = [
        RegistryPackage(
            skill_id=version_map[
                package.skill_version_id
            ].skill_id,
            version=version_map[
                package.skill_version_id
            ].version_number,
            platform=package.target_platform,
            storage_key=package.storage_key,
            status=package.deletion_status,
        )
        for package in packages
    ]

    candidates = set(
        verified_candidates(
            [
                record for record in records
                if record.skill_id not in excluded_skill_ids
            ],
            [
                item for item in metadata
                if item.skill_id not in excluded_skill_ids
            ],
        )
    )

    metadata_by_version = {
        (item.skill_id, item.version): item
        for item in metadata
    }

    for record in records:
        if record.skill_id not in eligible_takedown_ids:
            continue

        if record.status != "active":
            continue

        item = metadata_by_version.get(
            (record.skill_id, record.version)
        )

        if (
            item is None
            or item.successful is not True
            or item.in_use is not False
        ):
            logger.warning(
                "Skipping ineligible or unverified takedown retention metadata: "
                "skill_id=%s version=%s",
                record.skill_id,
                record.version,
            )
            continue

        expected_key = (
            f"{record.skill_id}/{record.version}/"
            f"{record.platform}/package.zip"
        )

        if (
            record.platform not in {"claude_code", "codex"}
            or not 1 <= record.version <= 2147483647
            or record.storage_key != expected_key
        ):
            logger.warning(
                "Skipping invalid takedown package: %s",
                record.storage_key,
            )
            continue

        candidates.add(record.storage_key)

    marked = []

    for package in packages:
        if (
            package.storage_key in candidates
            and package.deletion_status == "active"
        ):
            package.deletion_status = "pending_deletion"
            package.pending_deletion_at = now
            marked.append(package.storage_key)

    db.flush()

    return sorted(marked)


def package_download_allowed(package: Package) -> bool:
    """Only active packages may receive new download links."""
    return package.deletion_status == "active"


def registry_download_url(
    db: Session,
    package_id: UUID,
    storage: PackageStorage,
) -> str:
    """Sign a registry package only while it is active."""

    lock_moderation_transaction(db)

    package = db.scalar(
        select(Package)
        .join(
            SkillVersion,
            Package.skill_version_id == SkillVersion.id,
        )
        .join(
            Skill,
            SkillVersion.skill_id == Skill.id,
        )
        .where(
            Package.id == package_id,
            Skill.taken_down_at.is_(None),
        )
        .with_for_update(of=Package)
        .execution_options(populate_existing=True)
    )

    if package is None:
        raise LookupError("Registry package not found")

    if not package_download_allowed(package):
        raise ValueError("Registry package is unavailable")

    return storage.download_url(package.storage_key)
