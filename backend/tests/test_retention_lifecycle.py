from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from backend.app.services.retention_lifecycle import (
    mark_pending_deletion,
    package_download_allowed,
    registry_download_url,
)


def make_records():
    skill_id = uuid4()
    versions = []
    packages = []

    for number in range(1, 8):
        version = SimpleNamespace(
            id=uuid4(),
            skill_id=skill_id,
            version_number=number,
            retention_successful=True,
            retention_in_use=False,
        )

        package = SimpleNamespace(
            id=uuid4(),
            skill_version_id=version.id,
            target_platform="codex",
            storage_key=f"{skill_id}/{number}/codex/package.zip",
            deletion_status="active",
            pending_deletion_at=None,
        )

        versions.append(version)
        packages.append(package)

    return versions, packages


def test_mark_pending_deletion():
    versions, packages = make_records()
    db = Mock()
    db.scalars.side_effect = [[], versions, packages]

    result = mark_pending_deletion(db)

    assert result == sorted(
        p.storage_key for p in packages[:2]
    )

    for package in packages[:2]:
        assert package.deletion_status == "pending_deletion"
        assert package.pending_deletion_at is not None

    for package in packages[2:]:
        assert package.deletion_status == "active"

    db.flush.assert_called_once()
    db.commit.assert_not_called()


def test_mark_protects_in_use_version():
    versions, packages = make_records()
    versions[0].retention_in_use = True

    db = Mock()
    db.scalars.side_effect = [[], versions, packages]

    assert mark_pending_deletion(db) == [
        packages[1].storage_key
    ]

    assert packages[0].deletion_status == "active"


@pytest.mark.parametrize(
    "field",
    ["retention_successful", "retention_in_use"],
)
def test_unverified_metadata_fails_closed(field, caplog):
    versions, packages = make_records()
    setattr(versions[0], field, None)

    db = Mock()
    db.scalars.side_effect = [[], versions, packages]

    assert mark_pending_deletion(db) == [
        packages[1].storage_key
    ]

    assert packages[0].deletion_status == "active"
    assert packages[1].deletion_status == "pending_deletion"

    assert all(
        p.deletion_status == "active"
        for p in packages[2:]
    )

    assert "Skipping unverified retention metadata" in caplog.text

    db.flush.assert_called_once()
    db.commit.assert_not_called()



def test_mark_is_repeatable():
    versions, packages = make_records()
    db = Mock()
    db.scalars.side_effect = [
        [], versions, packages,
        [], versions, packages,
    ]

    assert len(mark_pending_deletion(db)) == 2

    timestamp = packages[0].pending_deletion_at

    assert mark_pending_deletion(db) == []
    assert packages[0].pending_deletion_at == timestamp


@pytest.mark.parametrize(
    "status,allowed",
    [
        ("active", True),
        ("pending_deletion", False),
        ("deleted", False),
        ("unknown", False),
    ],
)
def test_download_policy(status, allowed):
    package = SimpleNamespace(deletion_status=status)

    assert package_download_allowed(package) is allowed


def test_active_package_download():
    package = SimpleNamespace(
        id=uuid4(),
        deletion_status="active",
        storage_key="registry/package.zip",
    )

    db = Mock()
    db.scalar.return_value = package

    storage = Mock()
    storage.download_url.return_value = "https://example.com/zip"

    assert registry_download_url(
        db, package.id, storage
    ) == "https://example.com/zip"

    storage.download_url.assert_called_once_with(
        package.storage_key
    )


@pytest.mark.parametrize(
    "status",
    ["pending_deletion", "deleted", "unknown"],
)
def test_unavailable_package_cannot_download(status):
    db = Mock()
    db.scalar.return_value = SimpleNamespace(
        deletion_status=status
    )

    storage = Mock()

    with pytest.raises(ValueError):
        registry_download_url(db, uuid4(), storage)

    storage.download_url.assert_not_called()


def test_missing_package_cannot_download():
    db = Mock()
    db.scalar.return_value = None
    storage = Mock()

    with pytest.raises(LookupError):
        registry_download_url(db, uuid4(), storage)

    storage.download_url.assert_not_called()


@pytest.mark.parametrize("days", [0, 29, 30, 31, 90])
def test_taken_down_packages_protected_with_hold(days):
    versions, packages = make_records()

    skill = SimpleNamespace(
        id=versions[0].skill_id,
        retention_hold=True,
        taken_down_at=(
            datetime.now(timezone.utc)
            - timedelta(days=days)
        ),
    )

    db = Mock()
    db.scalars.side_effect = [
        [skill], versions, packages
    ]

    assert mark_pending_deletion(db) == []

    assert all(
        package.deletion_status == "active"
        for package in packages
    )

    db.commit.assert_not_called()


def test_taken_down_skill_does_not_block_normal_retention():
    versions, packages = make_records()
    other_versions, other_packages = make_records()

    skill = SimpleNamespace(
        id=versions[0].skill_id,
        retention_hold=True,
        taken_down_at=datetime.now(timezone.utc),
    )

    db = Mock()
    db.scalars.side_effect = [
        [skill],
        versions + other_versions,
        packages + other_packages,
    ]

    assert mark_pending_deletion(db) == sorted(
        package.storage_key
        for package in other_packages[:2]
    )

    assert all(
        package.deletion_status == "active"
        for package in packages
    )

@pytest.mark.parametrize(
    "successful,in_use,eligible",
    [
        (True, False, True),
        (True, True, False),
        (False, False, False),
        (False, True, False),
        (None, False, False),
        (True, None, False),
        (None, None, False),
    ],
)
def test_takedown_requires_verified_metadata(
    successful, in_use, eligible, monkeypatch
):
    versions, packages = make_records()
    versions = versions[:1]
    packages = packages[:1]

    versions[0].retention_successful = successful
    versions[0].retention_in_use = in_use

    skill = SimpleNamespace(
        id=versions[0].skill_id,
        retention_hold=False,
        taken_down_at=datetime.now(timezone.utc) - timedelta(days=31),
    )

    # Isolate metadata validation from the temporary appeal safeguard.
    monkeypatch.setattr(
        "backend.app.services.retention_lifecycle.takedown_retention_eligible",
        lambda *args, **kwargs: True,
    )

    db = Mock()
    db.scalars.side_effect = [[skill], versions, packages]

    result = mark_pending_deletion(db)

    if eligible:
        assert result == [packages[0].storage_key]
        assert packages[0].deletion_status == "pending_deletion"
        assert packages[0].pending_deletion_at is not None
    else:
        assert result == []
        assert packages[0].deletion_status == "active"
        assert packages[0].pending_deletion_at is None

    db.commit.assert_not_called()


@pytest.mark.parametrize("days", [30, 31, 90])
def test_cleared_hold_does_not_verify_appeal_clearance(days):
    versions, packages = make_records()

    skill = SimpleNamespace(
        id=versions[0].skill_id,
        retention_hold=False,
        taken_down_at=datetime.now(timezone.utc) - timedelta(days=days),
    )

    db = Mock()
    db.scalars.side_effect = [[skill], versions, packages]

    assert mark_pending_deletion(db) == []

    assert all(
        package.deletion_status == "active"
        and package.pending_deletion_at is None
        for package in packages
    )

    db.commit.assert_not_called()
