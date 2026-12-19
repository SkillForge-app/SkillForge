from io import StringIO
from uuid import UUID

import pytest
from sqlalchemy import text

from backend.app.core.auth_dependencies import get_current_user
from backend.app.db.session import engine
from backend.app.main import app
from backend.app.schemas.moderation_ledger import TakedownLedgerEvent
from backend.app.services.moderation_ledger import (
    export_takedown_ledger,
    replay_takedown_ledger,
)
from backend.tests.database_guard import is_safe_test_database
from backend.tests.test_be14_moderation import published_skill as published_skill
from backend.tests.test_registry_api import BASE
from backend.tests.test_registry_api import setup as setup

pytestmark = pytest.mark.skipif(
    not is_safe_test_database(
        engine.url.render_as_string(hide_password=False)
    ),
    reason="Dedicated test database required",
)


def test_export_and_restore(published_skill):
    client, db, owner, admin, skill = published_skill
    skill_id = UUID(skill["id"])
    params = {"skill_id": skill_id}

    admin.role = "admin"
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    response = client.post(
        f"{BASE}/{skill_id}/takedown",
        json={"reason": "Restore protection test"},
    )

    assert response.status_code == 200, response.text

    destination = StringIO()
    count = export_takedown_ledger(db, destination)
    assert count >= 1

    event = next(
        item for item in (
            TakedownLedgerEvent.model_validate_json(line)
            for line in destination.getvalue().splitlines()
        )
        if item.skill_id == skill_id
    )

    assert event.spec_fingerprints
    assert event.admin_id == admin.id

    ledger = event.model_dump_json() + chr(10)

    # Simulate the database state before the takedown.
    db.execute(
        text("""
            UPDATE skills
            SET is_public = TRUE,
                taken_down_at = NULL,
                taken_down_by = NULL,
                takedown_reason = NULL
            WHERE id = :skill_id
        """),
        params,
    )

    for table in (
        "moderation_audit_log",
        "moderation_blocklist",
        "moderation_package_blocklist",
    ):
        db.execute(
            text(f"DELETE FROM {table} WHERE skill_id = :skill_id"),
            params,
        )

    db.commit()

    # Replay twice to verify idempotency.
    for _ in range(2):
        assert replay_takedown_ledger(
            db, StringIO(ledger)
        ) == 1

    row = db.execute(
        text("""
            SELECT is_public, taken_down_at
            FROM skills WHERE id = :skill_id
        """),
        params,
    ).one()

    assert row.is_public is False
    assert row.taken_down_at is not None

    assert db.execute(
        text("""
            SELECT count(*) FROM moderation_audit_log
            WHERE id = :event_id
        """),
        {"event_id": event.event_id},
    ).scalar_one() == 1

    for fingerprint in event.spec_fingerprints:
        assert db.execute(
            text("""
                SELECT EXISTS (
                    SELECT 1 FROM moderation_blocklist
                    WHERE fingerprint = :fingerprint
                )
            """),
            {"fingerprint": fingerprint},
        ).scalar_one()

    for endpoint in (
        BASE,
        f"{BASE}/search",
        f"{BASE}/semantic-search",
    ):
        response = client.get(
            endpoint,
            params={"q": skill["name"], "limit": 100},
        )
        assert response.status_code == 200
        assert str(skill_id) not in {
            item["id"] for item in response.json()
        }


def test_invalid_ledger_is_rejected(published_skill):
    _, db, _, _, _ = published_skill

    with pytest.raises(ValueError):
        replay_takedown_ledger(
            db, StringIO('{"invalid":true}\n')
        )


def test_replay_with_missing_admin(published_skill):
    from datetime import datetime, timezone
    from uuid import uuid4

    _, db, _, _, skill = published_skill

    skill_id = UUID(skill["id"])
    missing_admin_id = uuid4()

    event = TakedownLedgerEvent(
        schema_version=1,
        event_id=uuid4(),
        action="takedown",
        skill_id=skill_id,
        admin_id=missing_admin_id,
        spec_fingerprints=("c" * 64,),
        package_checksums=("d" * 64,),
        reason="Restore with missing administrator",
        created_at=datetime.now(timezone.utc),
    )

    assert not db.execute(
        text("SELECT EXISTS (SELECT 1 FROM users WHERE id = :id)"),
        {"id": missing_admin_id},
    ).scalar_one()

    for _ in range(2):
        assert replay_takedown_ledger(
            db, StringIO(event.model_dump_json() + "\n")
        ) == 1

    row = db.execute(
        text("""
            SELECT is_public, taken_down_at, taken_down_by
            FROM skills WHERE id = :id
        """),
        {"id": skill_id},
    ).one()

    assert row.is_public is False
    assert row.taken_down_at == event.created_at
    assert row.taken_down_by == missing_admin_id

    assert db.execute(
        text("""
            SELECT admin_id FROM moderation_audit_log
            WHERE id = :id
        """),
        {"id": event.event_id},
    ).scalar_one() == missing_admin_id

    assert db.execute(
        text("""
            SELECT EXISTS (
                SELECT 1 FROM moderation_blocklist
                WHERE fingerprint = :fingerprint
            )
        """),
        {"fingerprint": "c" * 64},
    ).scalar_one()

    assert db.execute(
        text("""
            SELECT EXISTS (
                SELECT 1 FROM moderation_package_blocklist
                WHERE checksum = :checksum
            )
        """),
        {"checksum": "d" * 64},
    ).scalar_one()
