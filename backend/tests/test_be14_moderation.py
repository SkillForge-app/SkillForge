from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from backend.app.core.auth_dependencies import get_current_user
from backend.app.db.models import Skill
from backend.app.db.session import engine
from backend.app.main import app
from backend.tests.database_guard import is_safe_test_database
from backend.tests.test_registry_api import (
    BASE,
    create,
    payload,
    publish,
)
from backend.tests.test_registry_api import setup as setup


pytestmark = pytest.mark.skipif(
    not is_safe_test_database(
        engine.url.render_as_string(hide_password=False)
    ),
    reason="Dedicated test database required",
)


@pytest.fixture
def published_skill(setup):
    client, db, owner, other = setup

    skill = create(client)
    publish(client, skill["id"])

    return client, db, owner, other, skill


def test_admin_takedown(published_skill):
    client, db, owner, admin, skill = published_skill

    admin.role = "admin"
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    response = client.post(
        f"{BASE}/{skill['id']}/takedown",
        json={"reason": "Policy violation"},
    )

    assert response.status_code == 200, response.text

    result = response.json()

    assert result["is_public"] is False
    assert result["taken_down_at"] is not None
    assert result["taken_down_by"] == str(admin.id)
    assert result["takedown_reason"] == "Policy violation"


def test_normal_user_cannot_takedown(published_skill):
    client, db, owner, other, skill = published_skill

    response = client.post(
        f"{BASE}/{skill['id']}/takedown",
        json={"reason": "Test reason"},
    )

    assert response.status_code == 403


def test_anonymous_cannot_takedown(published_skill):
    client, db, owner, other, skill = published_skill

    app.dependency_overrides.pop(get_current_user)

    response = client.post(
        f"{BASE}/{skill['id']}/takedown",
        json={"reason": "Test reason"},
    )

    assert response.status_code == 401


def test_takedown_hides_skill_and_prevents_republish(
    published_skill,
):
    client, db, owner, admin, skill = published_skill

    skill_id = skill["id"]

    admin.role = "admin"
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    response = client.post(
        f"{BASE}/{skill_id}/takedown",
        json={"reason": "Policy violation"},
    )

    assert response.status_code == 200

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

        assert skill_id not in {
            item["id"] for item in response.json()
        }

    app.dependency_overrides[get_current_user] = lambda: owner

    response = client.post(
        f"{BASE}/{skill_id}/publish"
    )

    assert response.status_code == 409

    response = client.post(
        f"{BASE}/{skill_id}/versions",
        json=payload(
            name=skill["name"],
            version="2.0",
        ),
    )

    assert response.status_code == 409


def test_takedown_preserves_embedding(published_skill):
    client, db, owner, admin, skill = published_skill

    admin.role = "admin"
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    response = client.post(
        f"{BASE}/{skill['id']}/takedown",
        json={"reason": "Policy violation"},
    )

    assert response.status_code == 200

    count = db.execute(
        text("""
            SELECT count(*)
            FROM skill_registry_embeddings
            WHERE skill_id = :skill_id
        """),
        {"skill_id": skill["id"]},
    ).scalar_one()

    assert count == 1


@pytest.mark.parametrize("reason", ["", "   ", "x" * 1001])
def test_invalid_takedown_reason(published_skill, reason):
    client, db, owner, admin, skill = published_skill

    admin.role = "admin"
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    response = client.post(
        f"{BASE}/{skill['id']}/takedown",
        json={"reason": reason},
    )

    assert response.status_code == 422


def test_database_prevents_public_takedown(published_skill):
    client, db, owner, admin, skill = published_skill

    admin.role = "admin"
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    response = client.post(
        f"{BASE}/{skill['id']}/takedown",
        json={"reason": "Policy violation"},
    )

    assert response.status_code == 200

    item = db.get(Skill, UUID(skill["id"]))

    with pytest.raises(IntegrityError):
        with db.begin_nested():
            item.is_public = True
            db.flush()


def test_takedown_hides_nearest_semantic_match(setup):
    import json

    client, db, owner, admin = setup

    blocked = create(client)
    publish(client, blocked["id"])

    public_ids = set()

    for _ in range(10):
        public = create(client)
        publish(client, public["id"])
        public_ids.add(public["id"])

        db.execute(
            text("""
                UPDATE skill_registry_embeddings
                SET embedding = CAST(:vector AS vector)
                WHERE skill_id = :skill_id
            """),
            {
                "vector": json.dumps(
                    [0.8, 0.6] + [0.0] * 382
                ),
                "skill_id": public["id"],
            },
        )

    db.commit()

    # The blocked candidate is the exact nearest match.
    response = client.get(
        f"{BASE}/semantic-search",
        params={"q": "LLM", "limit": 1},
    )

    assert response.status_code == 200
    assert response.json()[0]["id"] == blocked["id"]

    admin.role = "admin"
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    response = client.post(
        f"{BASE}/{blocked['id']}/takedown",
        json={"reason": "Moderation regression test"},
    )

    assert response.status_code == 200

    response = client.get(
        f"{BASE}/semantic-search",
        params={"q": "LLM", "limit": 10},
    )

    assert response.status_code == 200

    returned = {item["id"] for item in response.json()}

    assert blocked["id"] not in returned
    assert returned == public_ids

    response = client.get(
        f"{BASE}/search",
        params={"q": "LLM", "limit": 100},
    )

    assert response.status_code == 200
    assert blocked["id"] not in {
        item["id"] for item in response.json()
    }

    retained = db.execute(
        text("""
            SELECT count(*)
            FROM skill_registry_embeddings
            WHERE skill_id = :skill_id
        """),
        {"skill_id": blocked["id"]},
    ).scalar_one()

    assert retained == 1


@pytest.mark.parametrize("rename", [False, True])
def test_blocklist_prevents_republication(setup, rename):
    from copy import deepcopy

    client, db, owner, admin = setup

    data = payload()

    original = create(client, data)
    publish(client, original["id"])

    admin.role = "admin"
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    response = client.post(
        f"{BASE}/{original['id']}/takedown",
        json={"reason": "Policy violation"},
    )

    assert response.status_code == 200

    count = db.execute(
        text("""
            SELECT count(*)
            FROM moderation_blocklist
            WHERE skill_id = :skill_id
        """),
        {"skill_id": original["id"]},
    ).scalar_one()

    assert count >= 1

    duplicate = deepcopy(data)

    if rename:
        duplicate["spec"]["skill"]["name"] += "-copy"
        duplicate["spec"]["skill"]["version"] = "2.0"

    app.dependency_overrides[get_current_user] = lambda: owner

    recreated = create(client, duplicate)

    assert recreated["id"] != original["id"]

    response = client.post(
        f"{BASE}/{recreated['id']}/publish"
    )

    assert response.status_code == 409

    response = client.get(
        f"{BASE}/{recreated['id']}"
    )

    assert response.status_code == 200
    assert response.json()["is_public"] is False


def test_fingerprint_is_independent_of_name_and_version():
    from copy import deepcopy
    from backend.app.services.moderation_blocklist import fingerprint_spec

    first = payload()["spec"]
    second = deepcopy(first)

    second["skill"]["name"] = "renamed-skill"
    second["skill"]["version"] = "2.0"

    assert fingerprint_spec(first) == fingerprint_spec(second)


def test_package_checksum_remains_blocked_after_deletion(setup):
    from fastapi import HTTPException
    from sqlalchemy import select

    from backend.app.db.models import Package, SkillVersion
    from backend.app.services.moderation_blocklist import (
        ensure_package_not_blocked,
    )

    client, db, owner, admin = setup

    skill = create(client)
    publish(client, skill["id"])

    version = db.scalar(
        select(SkillVersion).where(
            SkillVersion.skill_id == UUID(skill["id"])
        )
    )

    assert version is not None

    checksum = "b" * 64

    package = Package(
        skill_version_id=version.id,
        target_platform="claude_code",
        storage_key="test/package.zip",
        checksum=checksum,
    )

    db.add(package)
    db.commit()

    ensure_package_not_blocked(db, checksum)

    admin.role = "admin"
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    response = client.post(
        f"{BASE}/{skill['id']}/takedown",
        json={"reason": "Policy violation"},
    )

    assert response.status_code == 200

    with pytest.raises(HTTPException) as error:
        ensure_package_not_blocked(db, checksum)

    assert error.value.status_code == 409

    db.delete(package)
    db.commit()

    with pytest.raises(HTTPException) as error:
        ensure_package_not_blocked(db, checksum)

    assert error.value.status_code == 409

    ensure_package_not_blocked(db, "c" * 64)


def test_takedown_audit_is_recorded_once(setup):
    client, db, owner, admin = setup

    skill = create(client)
    publish(client, skill["id"])

    admin.role = "admin"
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    for reason in ("Policy violation", "Repeated request"):
        response = client.post(
            f"{BASE}/{skill['id']}/takedown",
            json={"reason": reason},
        )

        assert response.status_code == 200

    records = db.execute(
        text("""
            SELECT skill_id, admin_id, action,
                   reason, created_at
            FROM moderation_audit_log
            WHERE skill_id = :skill_id
        """),
        {"skill_id": skill["id"]},
    ).mappings().all()

    assert len(records) == 1

    record = records[0]

    assert str(record["skill_id"]) == skill["id"]
    assert record["admin_id"] == admin.id
    assert record["action"] == "takedown"
    assert record["reason"] == "Policy violation"
    assert record["created_at"] is not None


def test_blocked_historical_version_prevents_publication(setup):
    from sqlalchemy import select

    from backend.app.db.models import SkillVersion
    from backend.app.services.moderation_blocklist import block_spec

    client, db, owner, admin = setup

    skill = create(client)
    skill_id = UUID(skill["id"])

    first = db.scalar(
        select(SkillVersion)
        .where(SkillVersion.skill_id == skill_id)
    )

    assert first is not None

    second = payload(
        name=skill["name"],
        version="2.0",
    )

    second["spec"]["skill"]["summary"] = (
        "A distinct safe skill for technical documentation."
    )

    response = client.post(
        f"{BASE}/{skill_id}/versions",
        json=second,
    )

    assert response.status_code == 201, response.text

    block_spec(db, skill_id, first.spec_data)
    db.commit()

    response = client.post(
        f"{BASE}/{skill_id}/publish"
    )

    assert response.status_code == 409

    db.expire_all()
    assert db.get(Skill, skill_id).is_public is False


def test_ledger_failure_never_applies_takedown(
    published_skill, be14_external_ledger_test_storage
):
    client, db, owner, admin, skill = published_skill

    admin.role = "admin"
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    storage = be14_external_ledger_test_storage
    storage.client.put_object.side_effect = OSError("Unavailable")

    response = client.post(
        f"{BASE}/{skill['id']}/takedown",
        json={"reason": "Storage failure test"},
    )

    assert response.status_code == 503

    db.expire_all()

    stored = db.get(Skill, UUID(skill["id"]))

    assert stored.is_public is True
    assert stored.taken_down_at is None

    assert db.execute(
        text("""
            SELECT count(*) FROM moderation_audit_log
            WHERE skill_id = :skill_id
        """),
        {"skill_id": stored.id},
    ).scalar_one() == 0
