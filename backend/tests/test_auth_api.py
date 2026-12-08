from uuid import UUID, uuid4
from sqlalchemy.orm import Session
from backend.app.db.session import engine, get_db
from backend.app.db.models import User

from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.core.config import settings
from backend.app.api.routes import auth
from backend.app.schemas.auth import OAuthUserInfo


client = TestClient(app)


@pytest.fixture(autouse=True)
def disable_oauth(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_CLIENT_ID", "")
    monkeypatch.setattr(settings, "GITHUB_CLIENT_SECRET", "")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "")


def test_github_oauth_not_configured():
    response = client.get("/api/v1/auth/github/login")

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "github OAuth is not configured"
    )


def test_google_oauth_not_configured():
    response = client.get("/api/v1/auth/google/login")

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "google OAuth is not configured"
    )


def test_invalid_oauth_provider():
    response = client.get("/api/v1/auth/facebook/login")

    assert response.status_code == 422


@pytest.mark.parametrize("provider", ["github", "google"])
def test_oauth_callback_not_configured(provider):
    response = client.get(
        f"/api/v1/auth/{provider}/callback"
    )

    assert response.status_code == 503


@pytest.mark.parametrize("provider", ["github", "google"])
def test_verified_oauth_callback(
    provider,
    monkeypatch,
):
    identity = OAuthUserInfo(
        provider=provider,
        provider_user_id="12345",
        email="test@example.com",
        email_verified=True,
        full_name="Test User",
    )

    mocked_identity = AsyncMock(
        return_value=identity
    )

    monkeypatch.setattr(
        auth,
        "get_oauth_identity",
        mocked_identity,
    )

    response = client.get(
        f"/api/v1/auth/{provider}/callback"
    )

    assert response.status_code == 200

    data = response.json()
    assert data["user"]["email"] == str(identity.email)
    assert data["user"]["role"] == "user"
    assert data["token"]["access_token"]
    assert data["token"]["expires_in"] > 0

    mocked_identity.assert_awaited_once()


def test_invalid_callback_provider():
    response = client.get(
        "/api/v1/auth/facebook/callback"
    )

    assert response.status_code == 422


def test_auth_endpoints_in_openapi():
    schema = app.openapi()

    assert "/api/v1/auth/{provider}/login" in schema["paths"]
    assert "/api/v1/auth/{provider}/callback" in schema["paths"]


def test_health_endpoint_still_works():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"





@pytest.fixture(autouse=True)
def auth_database(monkeypatch):
    monkeypatch.setattr(
        settings,
        "JWT_SECRET_KEY",
        "test-only-secret-key-for-auth-integration-2026",
    )

    connection = engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    def override_db():
        yield session

    app.dependency_overrides[get_db] = override_db

    try:
        yield session
    finally:
        app.dependency_overrides.pop(get_db, None)
        session.close()
        transaction.rollback()
        connection.close()


def register_account():
    payload = {
        "email": f"{uuid4()}@example.com",
        "password": "StrongPassword123!",
        "full_name": "Test User",
    }

    response = client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201, response.text

    return payload, response.json()


def auth_headers(data):
    return {
        "Authorization": "Bearer " + data["token"]["access_token"]
    }


def test_email_registration(auth_database):
    payload, data = register_account()

    assert data["user"]["role"] == "user"
    assert data["user"]["email"] == payload["email"]
    assert data["token"]["expires_in"] > 0
    assert "password_hash" not in data["user"]

    user = auth_database.get(User, UUID(data["user"]["id"]))
    assert user is not None
    assert user.password_hash != payload["password"]
    assert user.password_hash.startswith("$argon2")


def test_duplicate_email():
    payload, _ = register_account()
    payload["email"] = payload["email"].upper()

    response = client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 409


def test_email_login():
    payload, data = register_account()

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": payload["email"],
            "password": payload["password"],
        },
    )

    assert response.status_code == 200
    assert response.json()["user"]["id"] == data["user"]["id"]


def test_wrong_password():
    payload, _ = register_account()

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": payload["email"],
            "password": "wrong-password",
        },
    )

    assert response.status_code == 401


def test_invalid_registration():
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "invalid",
            "password": "123",
            "full_name": "A",
        },
    )
    assert response.status_code == 422


def test_role_escalation_rejected():
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "admin@example.com",
            "password": "StrongPassword123!",
            "full_name": "Test Admin",
            "role": "admin",
        },
    )
    assert response.status_code == 422


def test_current_user():
    _, data = register_account()

    response = client.get(
        "/api/v1/auth/me",
        headers=auth_headers(data),
    )

    assert response.status_code == 200
    assert response.json()["id"] == data["user"]["id"]


def test_missing_token():
    assert client.get("/api/v1/auth/me").status_code == 401


def test_invalid_token():
    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer invalid-token"},
    )
    assert response.status_code == 401


def test_admin_requires_authentication():
    response = client.get("/api/v1/auth/admin/check")
    assert response.status_code == 401


def test_normal_user_cannot_access_admin():
    _, data = register_account()

    response = client.get(
        "/api/v1/auth/admin/check",
        headers=auth_headers(data),
    )

    assert response.status_code == 403


def test_admin_access(auth_database):
    _, data = register_account()

    user = auth_database.get(User, UUID(data["user"]["id"]))
    user.role = "admin"
    auth_database.commit()

    response = client.get(
        "/api/v1/auth/admin/check",
        headers=auth_headers(data),
    )

    assert response.status_code == 200
    assert response.json()["role"] == "admin"


def test_disabled_account(auth_database):
    _, data = register_account()

    user = auth_database.get(User, UUID(data["user"]["id"]))
    user.is_active = False
    auth_database.commit()

    response = client.get(
        "/api/v1/auth/me",
        headers=auth_headers(data),
    )

    assert response.status_code == 401


@pytest.mark.parametrize("provider", ["github", "google"])
def test_oauth_account_persistence(provider, monkeypatch):
    identity = OAuthUserInfo(
        provider=provider,
        provider_user_id=str(uuid4()),
        email=f"{uuid4()}@example.com",
        email_verified=True,
        full_name="OAuth User",
    )

    monkeypatch.setattr(
        auth,
        "get_oauth_identity",
        AsyncMock(return_value=identity),
    )

    url = f"/api/v1/auth/{provider}/callback"

    first = client.get(url)
    second = client.get(url)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["user"]["id"] == second.json()["user"]["id"]


def test_oauth_email_collision(monkeypatch):
    payload, _ = register_account()

    identity = OAuthUserInfo(
        provider="google",
        provider_user_id=str(uuid4()),
        email=payload["email"],
        email_verified=True,
        full_name="OAuth User",
    )

    monkeypatch.setattr(
        auth,
        "get_oauth_identity",
        AsyncMock(return_value=identity),
    )

    response = client.get("/api/v1/auth/google/callback")
    assert response.status_code == 409
