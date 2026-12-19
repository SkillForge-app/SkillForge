from uuid import UUID, uuid4

import pytest

from backend.app.core.auth_dependencies import get_current_user
from backend.app.db.models import Skill
from backend.app.db.session import engine
from backend.app.main import app
from backend.tests.database_guard import is_safe_test_database
from backend.tests.test_registry_api import BASE, create
from backend.tests.test_registry_api import setup as setup


pytestmark = pytest.mark.skipif(
    not is_safe_test_database(
        engine.url.render_as_string(hide_password=False)
    ),
    reason="Dedicated test database required",
)


@pytest.fixture
def hold_setup(setup):
    client, db, owner, admin = setup

    skill = create(client)

    admin.role = "admin"
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    endpoint = f"{BASE}/{skill['id']}/retention-hold"

    return client, db, owner, admin, skill, endpoint


def test_admin_can_enable_and_clear_hold(hold_setup):
    client, db, _, _, skill, endpoint = hold_setup

    response = client.patch(
        endpoint,
        json={
            "retention_hold": True,
            "retention_hold_reason": "Appeal under review",
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["retention_hold"] is True
    assert response.json()["retention_hold_reason"] == "Appeal under review"

    item = db.get(Skill, UUID(skill["id"]))
    db.refresh(item)

    assert item.retention_hold is True
    assert item.retention_hold_reason == "Appeal under review"

    response = client.patch(
        endpoint,
        json={"retention_hold": False},
    )

    assert response.status_code == 200, response.text
    assert response.json()["retention_hold"] is False
    assert response.json()["retention_hold_reason"] is None

    db.refresh(item)

    assert item.retention_hold is False
    assert item.retention_hold_reason is None


def test_admin_can_enable_hold_without_reason(hold_setup):
    client, _, _, _, _, endpoint = hold_setup

    response = client.patch(
        endpoint,
        json={"retention_hold": True},
    )

    assert response.status_code == 200, response.text
    assert response.json()["retention_hold"] is True
    assert response.json()["retention_hold_reason"] is None


def test_regular_user_cannot_set_hold(hold_setup):
    client, db, owner, _, skill, endpoint = hold_setup

    app.dependency_overrides[get_current_user] = lambda: owner

    response = client.patch(
        endpoint,
        json={"retention_hold": True},
    )

    assert response.status_code == 403

    item = db.get(Skill, UUID(skill["id"]))
    db.refresh(item)

    assert item.retention_hold is False


def test_anonymous_user_cannot_set_hold(hold_setup):
    client, _, _, _, _, endpoint = hold_setup

    app.dependency_overrides.pop(get_current_user)

    response = client.patch(
        endpoint,
        json={"retention_hold": True},
    )

    assert response.status_code == 401


def test_inactive_admin_cannot_set_hold(hold_setup):
    client, db, _, admin, _, endpoint = hold_setup

    admin.is_active = False
    db.commit()

    response = client.patch(
        endpoint,
        json={"retention_hold": True},
    )

    assert response.status_code == 403


def test_unknown_skill_returns_404(hold_setup):
    client, _, _, _, _, _ = hold_setup

    response = client.patch(
        f"{BASE}/{uuid4()}/retention-hold",
        json={"retention_hold": True},
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"retention_hold": "true"},
        {"retention_hold": 1},
        {"retention_hold": None},
        {"retention_hold": True, "unknown": True},
        {
            "retention_hold": True,
            "retention_hold_reason": "x" * 1001,
        },
        {
            "retention_hold": False,
            "retention_hold_reason": "Invalid reason",
        },
    ],
)
def test_invalid_hold_requests(hold_setup, body):
    client, _, _, _, _, endpoint = hold_setup

    response = client.patch(endpoint, json=body)

    assert response.status_code == 422, response.text
