"""P0: GET /projects lists the caller's own projects; admins see all only with scope=all."""

from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.db.session import engine, get_db
from backend.app.main import app
from backend.tests.database_guard import is_safe_test_database

pytestmark = pytest.mark.skipif(
    not is_safe_test_database(engine.url.render_as_string(hide_password=False)),
    reason="Dedicated test database required",
)

URL = "/api/v1/projects"


@pytest.fixture
def setup(auth_headers_factory):
    with engine.connect() as connection:
        transaction = connection.begin()
        db = Session(bind=connection, join_transaction_mode="create_savepoint")

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db

        try:
            with TestClient(app) as client:
                user = auth_headers_factory(db)
                other = auth_headers_factory(db)
                admin = auth_headers_factory(db, role="admin")
                db.commit()
                yield client, user, other, admin
        finally:
            app.dependency_overrides.pop(get_db, None)
            db.close()
            transaction.rollback()


def user_id(headers):
    token = headers["Authorization"].removeprefix("Bearer ")
    # The test only reads the subject of a token it just minted.
    return jwt.decode(token, options={"verify_signature": False})["sub"]


def create_project(client, headers):
    response = client.post(
        URL,
        json={"name": f"Scope test {uuid4()}"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def listed_ids(client, headers, query=""):
    response = client.get(f"{URL}{query}", headers=headers)
    assert response.status_code == 200, response.text
    return {project["id"] for project in response.json()}


def test_project_response_has_owner_id(setup):
    client, user, _, _ = setup
    project = create_project(client, user)

    assert project["owner_id"] == user_id(user)

    response = client.get(f"{URL}/{project['id']}", headers=user)
    assert response.json()["owner_id"] == user_id(user)


def test_user_sees_only_own_projects(setup):
    client, user, other, admin = setup
    mine = create_project(client, user)
    theirs = create_project(client, other)
    admins = create_project(client, admin)

    ids = listed_ids(client, user)

    assert mine["id"] in ids
    assert theirs["id"] not in ids
    assert admins["id"] not in ids
    assert listed_ids(client, user, "?scope=mine") == ids


def test_admin_sees_own_projects_by_default(setup):
    client, user, _, admin = setup
    users = create_project(client, user)
    admins = create_project(client, admin)

    response = client.get(URL, headers=admin)
    assert response.status_code == 200
    assert {p["owner_id"] for p in response.json()} == {user_id(admin)}

    ids = listed_ids(client, admin)
    assert admins["id"] in ids
    assert users["id"] not in ids


def test_admin_with_scope_all_sees_all_projects(setup):
    client, user, other, admin = setup
    created = {
        create_project(client, user)["id"],
        create_project(client, other)["id"],
        create_project(client, admin)["id"],
    }

    assert created <= listed_ids(client, admin, "?scope=all")


def test_non_admin_with_scope_all_is_forbidden(setup):
    client, user, _, _ = setup
    create_project(client, user)

    response = client.get(f"{URL}?scope=all", headers=user)

    assert response.status_code == 403
    assert response.json()["detail"] == "Administrator access required for scope=all"


def test_unknown_scope_is_rejected(setup):
    client, user, _, _ = setup

    assert client.get(f"{URL}?scope=everyone", headers=user).status_code == 422
