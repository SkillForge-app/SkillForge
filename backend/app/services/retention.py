"""Registry retention policy. No physical deletion."""

import logging
from dataclasses import dataclass
from uuid import UUID

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RegistryPackage:
    skill_id: UUID
    version: int
    platform: str
    storage_key: str
    status: str = "active"


def retention_candidates(
    packages: list[RegistryPackage],
    successful: set[tuple[UUID, int]] | None,
    in_use: set[tuple[UUID, int]] | None,
) -> list[str]:
    if successful is None or in_use is None:
        raise ValueError("Complete retention metadata is required")

    protected = set(in_use)
    skills = {skill_id for skill_id, _ in successful}

    for skill_id in skills:
        versions = sorted(
            (
                version
                for sid, version in successful
                if sid == skill_id
            ),
            reverse=True,
        )
        protected.update(
            (skill_id, version) for version in versions[:5]
        )

    seen: set[str] = set()

    for package in packages:
        identity = (package.skill_id, package.version)

        if not 1 <= package.version <= 2147483647:
            raise ValueError("Invalid version")

        expected = (
            f"{package.skill_id}/{package.version}/"
            f"{package.platform}/package.zip"
        )

        if package.storage_key != expected:
            raise ValueError("Invalid registry storage key")

        if package.storage_key in seen:
            raise ValueError("Duplicate registry storage key")

        seen.add(package.storage_key)

        if package.status not in {
            "active", "pending_deletion", "deleted"
        }:
            raise ValueError("Invalid deletion status")

        if (
            package.platform not in {"claude_code", "codex"}
            or package.status != "active"
        ):
            protected.add(identity)

    return sorted(
        package.storage_key
        for package in packages
        if package.status == "active"
        and (package.skill_id, package.version) in successful
        and (package.skill_id, package.version) not in protected
    )


@dataclass(frozen=True)
class VersionMetadata:
    skill_id: UUID
    version: int
    successful: bool | None
    in_use: bool | None


def verified_candidates(
    packages: list[RegistryPackage],
    metadata: list[VersionMetadata],
) -> list[str]:
    records: dict[tuple[UUID, int], VersionMetadata] = {}

    for item in metadata:
        identity = (item.skill_id, item.version)

        if identity in records:
            raise ValueError("Duplicate version metadata")

        if not 1 <= item.version <= 2147483647:
            raise ValueError("Invalid version metadata")

        records[identity] = item

    unverified = {
        key for key, item in records.items()
        if item.successful is None or item.in_use is None
    }

    unverified.update(
        (package.skill_id, package.version)
        for package in packages
        if (package.skill_id, package.version) not in records
    )

    for skill_id, version in sorted(unverified):
        logger.warning(
            "Skipping unverified retention metadata: skill_id=%s version=%s",
            skill_id,
            version,
        )

    successful = {
        key for key, item in records.items()
        if item.successful is True
    }

    in_use = {
        key for key, item in records.items()
        if item.in_use is True
    }

    in_use.update(unverified)

    return retention_candidates(packages, successful, in_use)


def deletion_result(
    status: str,
    attempts: int,
    result: str,
) -> tuple[str, int]:
    """Validate a deletion result without performing storage operations."""

    if attempts < 0:
        raise ValueError("Invalid attempt count")

    if result not in {"deleted", "failed"}:
        raise ValueError("Invalid deletion result")

    if status == "deleted" and result == "deleted":
        return status, attempts

    if status != "pending_deletion":
        raise ValueError("Package is not pending deletion")

    if result == "deleted":
        return "deleted", attempts + 1

    return "pending_deletion", attempts + 1
