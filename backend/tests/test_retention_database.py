from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from backend.app.services.retention_hold import set_retention_hold
from backend.app.db.models import (
    Package,
    Skill,
    SkillVersion,
    User,
)
from backend.app.db.session import engine
from backend.app.services.retention_lifecycle import (
    mark_pending_deletion,
    registry_download_url,
)
from backend.tests.database_guard import is_safe_test_database


pytestmark = pytest.mark.skipif(
    not is_safe_test_database(
        engine.url.render_as_string(hide_password=False)
    ),
    reason="Dedicated test database required",
)


@pytest.fixture
def db():
    with engine.connect() as connection:
        transaction = connection.begin()
        session = Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            session.close()
            transaction.rollback()


def create_packages(db):
    user = User(
        email=f"{uuid4()}@example.com",
        full_name="Retention Test",
        role="user",
    )
    db.add(user)
    db.flush()

    skill = Skill(
        user_id=user.id,
        name="Retention Test",
    )
    db.add(skill)
    db.flush()

    packages = []

    for number in range(1, 8):
        version = SkillVersion(
            skill_id=skill.id,
            version_number=number,
            spec_data={},
            retention_successful=True,
            retention_in_use=False,
        )
        db.add(version)
        db.flush()

        package = Package(
            skill_version_id=version.id,
            target_platform="codex",
            storage_key=(
                f"{skill.id}/{number}/codex/package.zip"
            ),
            checksum="a" * 64,
        )
        db.add(package)
        packages.append(package)

    db.flush()
    return packages


def pending_package(db):
    package = create_packages(db)[0]
    package.deletion_status = "pending_deletion"
    package.pending_deletion_at = (
        datetime.now(timezone.utc)
        - timedelta(minutes=16)
    )
    db.flush()
    return package


def report(db, package_id, attempt_id, result):
    return db.execute(
        text(
            "SELECT public.report_package_deletion("
            ":package_id, :attempt_id, :result)"
        ),
        {
            "package_id": package_id,
            "attempt_id": attempt_id,
            "result": result,
        },
    ).scalar_one()


def test_database_mark_pending(db):
    packages = create_packages(db)

    assert mark_pending_deletion(db) == sorted(
        p.storage_key for p in packages[:2]
    )

    for package in packages:
        db.refresh(package)

    assert packages[0].deletion_status == "pending_deletion"
    assert packages[1].deletion_status == "pending_deletion"
    assert all(
        p.deletion_status == "active"
        for p in packages[2:]
    )


def test_failed_report_and_retry(db):
    package = pending_package(db)
    attempt = uuid4()

    assert report(
        db, package.id, attempt, "failed"
    ) == "pending_deletion"

    db.refresh(package)
    assert package.deletion_attempts == 1
    assert package.deleted_at is None

    assert report(
        db, package.id, attempt, "failed"
    ) == "pending_deletion"

    db.refresh(package)
    assert package.deletion_attempts == 1

    success_attempt = uuid4()

    assert report(
        db, package.id, success_attempt, "deleted"
    ) == "deleted"

    db.refresh(package)
    assert package.deletion_attempts == 2
    assert package.deleted_at is not None

    assert report(
        db, package.id, success_attempt, "deleted"
    ) == "deleted"

    db.refresh(package)
    assert package.deletion_attempts == 2


def test_active_package_rejects_report(db):
    package = create_packages(db)[0]

    with pytest.raises(DBAPIError):
        with db.begin_nested():
            report(db, package.id, uuid4(), "deleted")

    db.refresh(package)
    assert package.deletion_status == "active"
    assert package.deletion_attempts == 0


def test_conflicting_attempt_rejected(db):
    package = pending_package(db)
    attempt = uuid4()

    report(db, package.id, attempt, "failed")

    with pytest.raises(DBAPIError):
        with db.begin_nested():
            report(db, package.id, attempt, "deleted")

    db.refresh(package)
    assert package.deletion_attempts == 1
    assert package.deletion_status == "pending_deletion"


def test_unknown_result_rejected(db):
    package = pending_package(db)

    with pytest.raises(DBAPIError):
        with db.begin_nested():
            report(db, package.id, uuid4(), "unknown")


def test_public_execute_revoked(db):
    public_execute = db.execute(
        text("""
            SELECT EXISTS (
                SELECT 1
                FROM pg_proc AS p
                JOIN pg_namespace AS n
                    ON n.oid = p.pronamespace
                CROSS JOIN LATERAL aclexplode(p.proacl) AS a
                WHERE n.nspname = 'public'
                  AND p.proname = 'report_package_deletion'
                  AND a.grantee = 0
                  AND a.privilege_type = 'EXECUTE'
            )
        """)
    ).scalar_one()

    assert public_execute is False


def test_deletion_grace_period(db):
    package = create_packages(db)[0]
    package.deletion_status = "pending_deletion"
    package.pending_deletion_at = datetime.now(timezone.utc)
    db.flush()

    with pytest.raises(
        DBAPIError,
        match="Deletion grace period has not elapsed",
    ):
        with db.begin_nested():
            report(db, package.id, uuid4(), "deleted")

    db.refresh(package)

    assert package.deletion_status == "pending_deletion"
    assert package.deletion_attempts == 0
    assert package.deleted_at is None


def test_devops_role_permissions(db):
    role = "skillforge_package_retention"

    exists = db.execute(
        text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :role)"),
        {"role": role},
    ).scalar_one()

    if not exists:
        pytest.skip("Retention role not provisioned")

    package = pending_package(db)
    package_id = package.id

    assert db.execute(text("""
        SELECT has_function_privilege(
            'skillforge_package_retention',
            'public.report_package_deletion(uuid,uuid,text)',
            'EXECUTE'
        )
    """)).scalar_one()

    assert not db.execute(text("""
        SELECT has_any_column_privilege(
            'skillforge_package_retention',
            'public.packages',
            'UPDATE'
        )
    """)).scalar_one()

    assert not db.execute(text("""
        SELECT has_table_privilege(
            'skillforge_package_retention',
            'public.packages',
            'DELETE'
        )
    """)).scalar_one()

    db.execute(text("SET LOCAL ROLE skillforge_package_retention"))

    try:
        with pytest.raises(DBAPIError):
            with db.begin_nested():
                db.execute(text("""
                    UPDATE public.packages
                    SET deletion_status = 'deleted'
                """))

        with pytest.raises(DBAPIError):
            with db.begin_nested():
                db.execute(text("DELETE FROM public.packages"))

        assert report(
            db, package_id, uuid4(), "deleted"
        ) == "deleted"

    finally:
        db.execute(text("RESET ROLE"))

    db.refresh(package)
    assert package.deletion_status == "deleted"
    assert package.deletion_attempts == 1


def test_retention_function_owner(db):
    owner = db.execute(text("""
        SELECT r.rolname, r.rolsuper, r.rolcanlogin,
               r.rolcreaterole, r.rolcreatedb, r.rolbypassrls
        FROM pg_proc p
        JOIN pg_roles r ON r.oid = p.proowner
        WHERE p.oid =
            'public.report_package_deletion(uuid,uuid,text)'::regprocedure
    """)).one()

    if owner.rolname != "skillforge_retention_owner":
        pytest.skip("Retention permissions not provisioned")

    assert not owner.rolsuper
    assert not owner.rolcanlogin
    assert not owner.rolcreaterole
    assert not owner.rolcreatedb
    assert not owner.rolbypassrls


def test_database_missing_metadata_isolated(db, caplog):
    packages = create_packages(db)

    version = db.get(
        SkillVersion,
        packages[0].skill_version_id,
    )

    version.retention_successful = None
    db.flush()

    assert mark_pending_deletion(db) == [
        packages[1].storage_key
    ]

    for package in packages:
        db.refresh(package)

    assert packages[0].deletion_status == "active"
    assert packages[1].deletion_status == "pending_deletion"

    assert all(
        package.deletion_status == "active"
        for package in packages[2:]
    )

    assert "Skipping unverified retention metadata" in caplog.text


@pytest.mark.parametrize("days", [0, 29, 30, 31, 90])
@pytest.mark.parametrize("hold", [True, False])
def test_database_taken_down_protection(db, days, hold):
    packages = create_packages(db)

    version = db.get(
        SkillVersion,
        packages[0].skill_version_id,
    )

    skill = db.get(Skill, version.skill_id)

    admin = User(
        email=f"{uuid4()}@example.com",
        full_name="Retention Admin",
        role="admin",
    )

    db.add(admin)
    db.flush()

    skill.is_public = False
    skill.taken_down_at = (
        datetime.now(timezone.utc)
        - timedelta(days=days)
    )
    skill.taken_down_by = admin.id
    skill.takedown_reason = "Retention protection test"
    skill.retention_hold = hold

    db.flush()

    marked = mark_pending_deletion(db)
    eligible = days >= 30 and not hold

    if eligible:
        assert marked == sorted(
            package.storage_key for package in packages
        )
        assert all(
            package.deletion_status == "pending_deletion"
            and package.pending_deletion_at is not None
            for package in packages
        )
    else:
        assert marked == []
        assert all(
            package.deletion_status == "active"
            and package.pending_deletion_at is None
            for package in packages
        )



def test_database_taken_down_download_blocked(db):
    package = create_packages(db)[0]
    version = db.get(SkillVersion, package.skill_version_id)
    skill = db.get(Skill, version.skill_id)

    storage = Mock()
    storage.download_url.return_value = "https://example.com/package.zip"

    assert registry_download_url(
        db, package.id, storage
    ) == storage.download_url.return_value

    storage.reset_mock()

    admin = User(
        email=f"{uuid4()}@example.com",
        full_name="Retention Admin",
        role="admin",
    )

    db.add(admin)
    db.flush()

    skill.is_public = False
    skill.taken_down_at = datetime.now(timezone.utc)
    skill.taken_down_by = admin.id
    skill.takedown_reason = "Download protection test"

    db.flush()

    with pytest.raises(LookupError):
        registry_download_url(db, package.id, storage)

    storage.download_url.assert_not_called()
    assert package.deletion_status == "active"



def test_database_retention_hold_blocks_marking(db):
    packages = create_packages(db)

    version = db.get(SkillVersion, packages[0].skill_version_id)
    skill = db.get(Skill, version.skill_id)

    skill.retention_hold = True
    skill.retention_hold_reason = "Appeal under review"
    db.flush()

    assert mark_pending_deletion(db) == []

    assert all(
        package.deletion_status == "active"
        for package in packages
    )


def test_database_retention_hold_admin_required(db):
    from fastapi import HTTPException

    packages = create_packages(db)

    version = db.get(SkillVersion, packages[0].skill_version_id)
    skill = db.get(Skill, version.skill_id)
    owner = db.get(User, skill.user_id)

    with pytest.raises(HTTPException) as exc:
        set_retention_hold(
            db,
            skill.id,
            owner,
            retention_hold=True,
        )

    assert exc.value.status_code == 403
    assert skill.retention_hold is False



def test_database_takedown_missing_metadata(db, caplog):
    packages = create_packages(db)

    version = db.get(
        SkillVersion,
        packages[0].skill_version_id,
    )
    skill = db.get(Skill, version.skill_id)

    admin = User(
        email=f"{uuid4()}@example.com",
        full_name="Retention Admin",
        role="admin",
    )

    db.add(admin)
    db.flush()

    skill.is_public = False
    skill.taken_down_at = (
        datetime.now(timezone.utc) - timedelta(days=31)
    )
    skill.taken_down_by = admin.id
    skill.takedown_reason = "Missing metadata regression"
    skill.retention_hold = False

    version.retention_successful = None

    db.flush()

    marked = mark_pending_deletion(db)

    assert marked == sorted(
        package.storage_key for package in packages[1:]
    )

    for package in packages:
        db.refresh(package)

    assert packages[0].deletion_status == "active"
    assert packages[0].pending_deletion_at is None

    assert all(
        package.deletion_status == "pending_deletion"
        for package in packages[1:]
    )

    assert "Skipping unverified takedown retention metadata" in caplog.text
