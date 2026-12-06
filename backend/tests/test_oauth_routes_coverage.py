from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from authlib.integrations.base_client import OAuthError
from fastapi.testclient import TestClient
from starlette.responses import RedirectResponse

from backend.app.api.routes import auth
from backend.app.core.config import settings
from backend.app.main import app
from backend.app.schemas.auth import OAuthUserInfo


client = TestClient(app)


@pytest.fixture
def oauth_client(monkeypatch):
    monkeypatch.setattr(
        auth,
        "is_provider_configured",
        lambda provider: True,
    )

    monkeypatch.setattr(
        settings,
        "SESSION_SECRET_KEY",
        "test-only-oauth-session-secret",
    )

    monkeypatch.setattr(
        settings,
        "PUBLIC_BASE_URL",
        "https://skillforge.example.com",
    )

    provider_client = Mock()

    provider_client.authorize_redirect = AsyncMock(
        return_value=RedirectResponse(
            "https://provider.example.com/authorize",
            status_code=302,
        )
    )

    provider_client.authorize_access_token = AsyncMock()
    provider_client.get = AsyncMock()

    monkeypatch.setattr(
        auth.oauth,
        "create_client",
        lambda provider: provider_client,
    )

    return provider_client


@pytest.mark.parametrize("provider", ["github", "google"])
def test_oauth_login_redirect(provider, oauth_client):
    response = client.get(
        f"/api/v1/auth/{provider}/login",
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["location"] == (
        "https://provider.example.com/authorize"
    )

    oauth_client.authorize_redirect.assert_awaited_once()

    redirect_uri = (
        oauth_client.authorize_redirect.await_args.args[1]
    )

    assert redirect_uri == (
        f"https://skillforge.example.com/api/v1/auth/{provider}/callback"
    )


@pytest.mark.parametrize("action", ["login", "callback"])
def test_oauth_missing_session(action, oauth_client, monkeypatch):
    monkeypatch.setattr(settings, "SESSION_SECRET_KEY", "")

    response = client.get(
        f"/api/v1/auth/google/{action}"
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "OAuth session is not configured"
    )


@pytest.mark.parametrize("action", ["login", "callback"])
def test_oauth_unavailable_provider(
    action, oauth_client, monkeypatch
):
    monkeypatch.setattr(
        auth.oauth,
        "create_client",
        lambda provider: None,
    )

    response = client.get(
        f"/api/v1/auth/google/{action}"
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "OAuth provider is unavailable"
    )


@pytest.mark.parametrize(
    "token",
    [
        {},
        {"userinfo": {}},
        {
            "userinfo": {
                "sub": "123",
                "email": "test@example.com",
                "email_verified": False,
            }
        },
        {
            "userinfo": {
                "sub": "123",
                "email": "invalid-email",
                "email_verified": True,
            }
        },
    ],
)
def test_google_invalid_identity(token, oauth_client):
    oauth_client.authorize_access_token.return_value = token

    response = client.get(
        "/api/v1/auth/google/callback"
    )

    assert response.status_code == 401
    assert response.json()["detail"] == (
        "OAuth identity verification failed"
    )


def test_oauth_provider_authentication_error(oauth_client):
    oauth_client.authorize_access_token.side_effect = OAuthError(
        error="access_denied",
        description="Sensitive provider error",
    )

    response = client.get(
        "/api/v1/auth/google/callback"
    )

    assert response.status_code == 401
    assert response.json()["detail"] == (
        "OAuth authentication failed"
    )

    assert "Sensitive provider error" not in response.text


@pytest.mark.parametrize(
    "profile_status,email_status",
    [(502, 200), (200, 503)],
)
def test_github_identity_request_failure(
    profile_status, email_status, oauth_client
):
    oauth_client.authorize_access_token.return_value = {
        "access_token": "test-token"
    }

    oauth_client.get.side_effect = [
        Mock(status_code=profile_status),
        Mock(status_code=email_status),
    ]

    response = client.get(
        "/api/v1/auth/github/callback"
    )

    assert response.status_code == 502
    assert response.json()["detail"] == (
        "Failed to retrieve OAuth identity"
    )


def test_oauth_callback_provider_mismatch(
    oauth_client, monkeypatch
):
    identity = OAuthUserInfo(
        provider="github",
        provider_user_id="12345",
        email="test@example.com",
        email_verified=True,
        full_name="Test User",
    )

    monkeypatch.setattr(
        auth,
        "get_oauth_identity",
        AsyncMock(return_value=identity),
    )

    response = client.get(
        "/api/v1/auth/google/callback"
    )

    assert response.status_code == 401
    assert response.json()["detail"] == (
        "Invalid OAuth provider"
    )


@pytest.mark.parametrize("provider", ["github", "google"])
def test_oauth_verified_identity_reaches_service(
    provider, oauth_client, monkeypatch
):
    email = f"{uuid4()}@example.com"

    if provider == "google":
        oauth_client.authorize_access_token.return_value = {
            "userinfo": {
                "sub": "12345",
                "email": email,
                "email_verified": True,
                "name": "Test User",
            }
        }

    else:
        oauth_client.authorize_access_token.return_value = {
            "access_token": "test-token"
        }

        oauth_client.get.side_effect = [
            Mock(
                status_code=200,
                json=Mock(
                    return_value={
                        "id": 12345,
                        "login": "testuser",
                    }
                ),
            ),
            Mock(
                status_code=200,
                json=Mock(
                    return_value=[
                        {
                            "email": email,
                            "primary": True,
                            "verified": True,
                        }
                    ]
                ),
            ),
        ]

    from fastapi import HTTPException

    service = Mock(
        side_effect=HTTPException(
            status_code=409,
            detail="Test service boundary",
        )
    )

    monkeypatch.setattr(auth, "oauth_user", service)

    response = client.get(
        f"/api/v1/auth/{provider}/callback"
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Test service boundary"

    service.assert_called_once()

    identity = service.call_args.args[1]

    assert identity.provider == provider
    assert identity.provider_user_id == "12345"
    assert str(identity.email) == email
    assert identity.email_verified is True

    if provider == "github":
        assert oauth_client.get.await_count == 2

        assert [
            call.args[0]
            for call in oauth_client.get.await_args_list
        ] == ["user", "user/emails"]



def test_oauth_ignores_untrusted_host(oauth_client):
    response = client.get(
        "/api/v1/auth/github/login",
        headers={
            "Host": "untrusted.example.com",
            "X-Forwarded-Host": "untrusted.example.com",
        },
        follow_redirects=False,
    )

    assert response.status_code == 302

    assert oauth_client.authorize_redirect.await_args.args[1] == (
        "https://skillforge.example.com/api/v1/auth/github/callback"
    )

    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    "base_url",
    [
        "",
        "http://skillforge.example.com",
        "https://user:password@example.com",
        "https://example.com/path",
        "https://example.com?query=value",
        "https://example.com#fragment",
        "https://example.com:invalid",
        "ftp://example.com",
        "not-a-url",
    ],
)
def test_oauth_rejects_invalid_public_url(
    base_url, oauth_client, monkeypatch
):
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", base_url)

    response = client.get(
        "/api/v1/auth/github/login",
        follow_redirects=False,
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "OAuth public URL is not configured"
    )

    oauth_client.authorize_redirect.assert_not_awaited()


def test_oauth_allows_local_development_url(
    oauth_client, monkeypatch
):
    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(
        settings,
        "PUBLIC_BASE_URL",
        "http://localhost:3000",
    )

    response = client.get(
        "/api/v1/auth/google/login",
        follow_redirects=False,
    )

    assert response.status_code == 302

    assert oauth_client.authorize_redirect.await_args.args[1] == (
        "http://localhost:3000/api/v1/auth/google/callback"
    )
