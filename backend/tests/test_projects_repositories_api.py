from backend.tests.database_guard import is_safe_test_database

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

# Only allow this test module to run against the dedicated test DB.
database_url = os.environ.get("DATABASE_URL", "")
if not is_safe_test_database(database_url):
    pytest.skip(
        "Task 12 tests require DATABASE_URL pointing to skillforge_test",
        allow_module_level=True,
    )

from backend.app.core.config import settings  # noqa: E402 - Import after database safety guard
from backend.app.main import app  # noqa: E402 - Import after database safety guard
from backend.app.db.session import get_db  # noqa: E402 - Import after database safety guard

engine = create_engine(database_url, pool_pre_ping=True)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(
        settings,
        "JWT_SECRET_KEY",
        "test-only-project-authorization-key-2026",
    )

    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")

    def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as test_client:
            headers = register_user(test_client)
            test_client.headers.update(headers)
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        session.close()
        transaction.rollback()
        connection.close()


def create_project(client):
    response = client.post(
        "/api/v1/projects",
        json={
            "name": f"Task 12 Test {uuid4()}",
            "description": "Automated API test",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_repository(client, project_id):
    response = client.post(
        f"/api/v1/projects/{project_id}/repositories",
        json={
            "provider": "github",
            "repository_url": "https://github.com/example/test-repo",
            "default_branch": "main",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_project_crud(client):
    project = create_project(client)
    project_id = project["id"]

    response = client.get(f"/api/v1/projects/{project_id}")
    assert response.status_code == 200
    assert response.json()["id"] == project_id

    response = client.get("/api/v1/projects")
    assert response.status_code == 200
    assert any(p["id"] == project_id for p in response.json())

    response = client.patch(
        f"/api/v1/projects/{project_id}",
        json={"name": "Updated Task 12 Project"},
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Updated Task 12 Project"

    response = client.delete(f"/api/v1/projects/{project_id}")
    assert response.status_code == 204

    response = client.get(f"/api/v1/projects/{project_id}")
    assert response.status_code == 404


def test_repository_crud(client):
    project = create_project(client)
    project_id = project["id"]

    repository = create_repository(client, project_id)
    repository_id = repository["id"]

    assert repository["project_id"] == project_id

    response = client.get(f"/api/v1/repositories/{repository_id}")
    assert response.status_code == 200
    assert response.json()["id"] == repository_id

    response = client.get(
        f"/api/v1/projects/{project_id}/repositories"
    )
    assert response.status_code == 200
    assert any(r["id"] == repository_id for r in response.json())

    response = client.patch(
        f"/api/v1/repositories/{repository_id}",
        json={"default_branch": "develop"},
    )
    assert response.status_code == 200
    assert response.json()["default_branch"] == "develop"

    response = client.delete(f"/api/v1/repositories/{repository_id}")
    assert response.status_code == 204

    response = client.get(f"/api/v1/repositories/{repository_id}")
    assert response.status_code == 404


def test_missing_resources_return_404(client):
    missing_id = str(uuid4())

    assert client.get(
        f"/api/v1/projects/{missing_id}"
    ).status_code == 404

    assert client.get(
        f"/api/v1/repositories/{missing_id}"
    ).status_code == 404

    assert client.post(
        f"/api/v1/projects/{missing_id}/repositories",
        json={
            "provider": "github",
            "repository_url": "https://github.com/example/repo",
            "default_branch": "main",
        },
    ).status_code == 404


def test_invalid_project_returns_422(client):
    response = client.post(
        "/api/v1/projects",
        json={"name": ""},
    )
    assert response.status_code == 422


def test_invalid_repository_returns_422(client):
    project = create_project(client)

    response = client.post(
        f"/api/v1/projects/{project['id']}/repositories",
        json={
            "provider": "github",
            "repository_url": "not-a-valid-url",
        },
    )
    assert response.status_code == 422


def test_project_with_repository_is_deleted_with_it(client):
    # P2-6: a project delete removes its repositories instead of answering 409.
    project = create_project(client)
    repository = create_repository(client, project["id"])

    response = client.delete(
        f"/api/v1/projects/{project['id']}"
    )
    assert response.status_code == 204, response.text

    response = client.get(f"/api/v1/repositories/{repository['id']}")
    assert response.status_code == 404



def register_user(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": f"{uuid4()}@example.com",
            "password": "StrongPassword123!",
            "full_name": "Authorization Test User",
        },
    )

    assert response.status_code == 201, response.text

    return {
        "Authorization": (
            "Bearer " + response.json()["token"]["access_token"]
        )
    }


def test_project_requires_authentication(client):
    client.headers.pop("Authorization", None)

    response = client.get("/api/v1/projects")

    assert response.status_code == 401


def test_project_rejects_invalid_token(client):
    response = client.get(
        "/api/v1/projects",
        headers={"Authorization": "Bearer invalid-token"},
    )

    assert response.status_code == 401


def test_project_cross_user_access_denied(client):
    project = create_project(client)
    project_id = project["id"]

    other_headers = register_user(client)

    response = client.get(
        f"/api/v1/projects/{project_id}",
        headers=other_headers,
    )
    assert response.status_code == 404

    response = client.patch(
        f"/api/v1/projects/{project_id}",
        json={"name": "Unauthorized update"},
        headers=other_headers,
    )
    assert response.status_code == 404

    response = client.delete(
        f"/api/v1/projects/{project_id}",
        headers=other_headers,
    )
    assert response.status_code == 404

    response = client.get(
        "/api/v1/projects",
        headers=other_headers,
    )
    assert response.status_code == 200
    assert all(
        item["id"] != project_id
        for item in response.json()
    )

    response = client.get(f"/api/v1/projects/{project_id}")
    assert response.status_code == 200
    assert response.json()["name"] == project["name"]


def test_repository_cross_user_access_denied(client):
    project = create_project(client)
    project_id = project["id"]

    repository = create_repository(client, project_id)
    repository_id = repository["id"]

    other_headers = register_user(client)

    response = client.get(
        f"/api/v1/projects/{project_id}/repositories",
        headers=other_headers,
    )
    assert response.status_code == 404

    response = client.post(
        f"/api/v1/projects/{project_id}/repositories",
        json={
            "provider": "github",
            "repository_url": "https://github.com/example/repo",
        },
        headers=other_headers,
    )
    assert response.status_code == 404

    response = client.get(
        f"/api/v1/repositories/{repository_id}",
        headers=other_headers,
    )
    assert response.status_code == 404

    response = client.patch(
        f"/api/v1/repositories/{repository_id}",
        json={"default_branch": "unauthorized"},
        headers=other_headers,
    )
    assert response.status_code == 404

    response = client.delete(
        f"/api/v1/repositories/{repository_id}",
        headers=other_headers,
    )
    assert response.status_code == 404

    response = client.get(
        f"/api/v1/repositories/{repository_id}"
    )
    assert response.status_code == 200
    assert response.json()["default_branch"] == "main"


def test_spec_versions_cross_user_access_denied(client):
    project = create_project(client)
    project_id = project["id"]

    other_headers = register_user(client)

    response = client.get(
        f"/api/v1/projects/{project_id}/versions",
        headers=other_headers,
    )
    assert response.status_code == 404

    response = client.get(
        f"/api/v1/projects/{project_id}/versions/diff",
        params={"from_version": 1, "to_version": 2},
        headers=other_headers,
    )
    assert response.status_code == 404

    response = client.get(
        f"/api/v1/projects/{project_id}/versions"
    )
    assert response.status_code == 200


def test_cross_user_cannot_create_spec_version(client):
    from fastapi.encoders import jsonable_encoder

    from backend.tests.skillspec_fixtures import load_valid_spec

    project = create_project(client)
    project_id = project["id"]

    other_headers = register_user(client)

    response = client.post(
        f"/api/v1/projects/{project_id}/versions",
        headers=other_headers,
        json={"spec": jsonable_encoder(load_valid_spec())},
    )

    assert response.status_code == 404, response.text

    response = client.get(
        f"/api/v1/projects/{project_id}/versions"
    )

    assert response.status_code == 200
    assert response.json() == []
