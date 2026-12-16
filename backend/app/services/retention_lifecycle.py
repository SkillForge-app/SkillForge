"""Backend-owned package retention lifecycle."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import Package, SkillVersion
from backend.app.services.package_storage import PackageStorage
from backend.app.services.retention import (
    RegistryPackage,
    VersionMetadata,
    verified_candidates,
)


def mark_pending_deletion(db: Session) -> list[str]:
    """Mark verified retention candidates without deleting objects."""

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
        verified_candidates(records, metadata)
    )

    now = datetime.now(timezone.utc)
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

    package = db.scalar(
        select(Package)
        .where(Package.id == package_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if package is None:
        raise LookupError("Registry package not found")

    if not package_download_allowed(package):
        raise ValueError("Registry package is unavailable")

    return storage.download_url(package.storage_key)
