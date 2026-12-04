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
def test_verified_oauth_callback_pending(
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

    assert response.status_code == 501

    assert response.json()["detail"] == (
        "OAuth account integration is pending"
    )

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