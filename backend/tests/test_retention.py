from uuid import uuid4

import pytest

from backend.app.services.retention import (
    RegistryPackage,
    retention_candidates,
)


def test_retention_policy() -> None:
    skill = uuid4()

    def package(version: int, platform: str = "codex") -> RegistryPackage:
        return RegistryPackage(
            skill,
            version,
            platform,
            f"{skill}/{version}/{platform}/package.zip",
        )

    packages = [package(v) for v in range(1, 11)]
    successful = {(skill, v) for v in range(1, 11)}

    assert retention_candidates(
        packages, successful, {(skill, 1)}
    ) == sorted(
        package(v).storage_key for v in range(2, 6)
    )

    packages.append(package(2, "chatgpt"))
    packages.append(package(3, "generic"))

    assert retention_candidates(
        packages, successful, {(skill, 1)}
    ) == sorted(
        package(v).storage_key for v in (4, 5)
    )

    assert retention_candidates(packages, set(), set()) == []

    with pytest.raises(ValueError):
        retention_candidates(packages, None, set())

    with pytest.raises(ValueError):
        retention_candidates(packages, successful, None)

    with pytest.raises(ValueError):
        retention_candidates(
            [RegistryPackage(skill, 1, "codex", "invalid")],
            successful,
            set(),
        )

    with pytest.raises(ValueError):
        retention_candidates(
            [package(1), package(1)],
            successful,
            set(),
        )


def test_versions_are_protected_per_skill() -> None:
    first, second = uuid4(), uuid4()
    packages = [
        RegistryPackage(
            skill, v, "codex",
            f"{skill}/{v}/codex/package.zip",
        )
        for skill in (first, second)
        for v in range(1, 7)
    ]
    successful = {
        (p.skill_id, p.version) for p in packages
    }

    assert retention_candidates(
        packages, successful, set()
    ) == sorted(
        f"{skill}/1/codex/package.zip"
        for skill in (first, second)
    )


def test_unverified_metadata_blocks_retention(caplog) -> None:
    from backend.app.services.retention import (
        VersionMetadata,
        verified_candidates,
    )

    skill = uuid4()
    package = RegistryPackage(
        skill, 1, "codex",
        f"{skill}/1/codex/package.zip",
    )

    assert verified_candidates([package], []) == []

    assert verified_candidates(
        [package],
        [VersionMetadata(skill, 1, None, False)],
    ) == []

    assert verified_candidates(
        [package],
        [VersionMetadata(skill, 1, True, None)],
    ) == []

    assert "Skipping unverified retention metadata" in caplog.text

    assert verified_candidates(
        [package],
        [VersionMetadata(skill, 1, True, False)],
    ) == []


@pytest.mark.parametrize(
    "successful,in_use",
    [(None, False), (True, None), (None, None)],
)
def test_unverified_version_does_not_block_other_versions(
    successful, in_use, caplog
) -> None:
    from backend.app.services.retention import (
        VersionMetadata,
        verified_candidates,
    )

    skill = uuid4()

    packages = [
        RegistryPackage(
            skill, v, "codex",
            f"{skill}/{v}/codex/package.zip",
        )
        for v in range(1, 9)
    ]

    metadata = [
        VersionMetadata(skill, v, True, False)
        for v in range(2, 9)
    ]
    metadata.append(
        VersionMetadata(skill, 1, successful, in_use)
    )

    assert verified_candidates(packages, metadata) == sorted([
        packages[1].storage_key,
        packages[2].storage_key,
    ])

    assert "Skipping unverified retention metadata" in caplog.text



def test_verified_metadata_candidates() -> None:
    from backend.app.services.retention import (
        VersionMetadata,
        verified_candidates,
    )

    skill = uuid4()

    packages = [
        RegistryPackage(
            skill, v, "codex",
            f"{skill}/{v}/codex/package.zip",
        )
        for v in range(1, 8)
    ]

    metadata = [
        VersionMetadata(skill, v, True, v == 1)
        for v in range(1, 8)
    ]

    assert verified_candidates(
        packages, metadata
    ) == [packages[1].storage_key]


def test_deletion_success() -> None:
    from backend.app.services.retention import deletion_result

    assert deletion_result(
        "pending_deletion", 0, "deleted"
    ) == ("deleted", 1)


def test_deletion_retry() -> None:
    from backend.app.services.retention import deletion_result

    assert deletion_result(
        "pending_deletion", 1, "failed"
    ) == ("pending_deletion", 2)


def test_deletion_success_replay() -> None:
    from backend.app.services.retention import deletion_result

    assert deletion_result(
        "deleted", 2, "deleted"
    ) == ("deleted", 2)


@pytest.mark.parametrize(
    "status,attempts,result",
    [
        ("active", 0, "deleted"),
        ("active", 0, "failed"),
        ("deleted", 1, "failed"),
        ("pending_deletion", -1, "deleted"),
        ("pending_deletion", 0, "unknown"),
    ],
)
def test_invalid_deletion_result(
    status: str,
    attempts: int,
    result: str,
) -> None:
    from backend.app.services.retention import deletion_result

    with pytest.raises(ValueError):
        deletion_result(status, attempts, result)
