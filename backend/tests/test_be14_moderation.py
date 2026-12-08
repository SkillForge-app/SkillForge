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
