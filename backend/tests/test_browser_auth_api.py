import pytest
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.core.browser_session import COOKIE_NAME
from backend.app.core.session_dependencies import (
    issue_browser_session,
    load_browser_session,
    logout_browser_session,
)
from fastapi import Request, Response


def test_browser_session_api():
    redis = MagicMock()
    storage = {}

    def store(key, value, **kwargs):
        storage[key] = value
        return True

    def remove(key):
        return int(storage.pop(key, None) is not None)

    redis.set.side_effect = store
    redis.get.side_effect = storage.get
    redis.delete.side_effect = remove
    redis.ttl.side_effect = lambda key: 1800 if key in storage else -2

    app = FastAPI()
    user_id = uuid4()

    @app.post("/login")
    def login(request: Request, response: Response):
        session = issue_browser_session(
            request, response, redis, user_id, secure=True
        )
        return {"csrf_token": session.csrf_token}

    @app.get("/session")
    def session(request: Request):
        current = load_browser_session(request, redis)
        return {"user_id": str(current.user_id)}

    @app.post("/protected")
    def protected(request: Request):
        load_browser_session(request, redis)
        return {"ok": True}

    @app.post("/logout")
    def logout(request: Request):
        response = Response(status_code=204)
        logout_browser_session(
            request, response, redis, secure=True
        )
        return response

    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/session").status_code == 401

        result = client.post("/login")
        assert result.status_code == 200

        cookie = result.headers["set-cookie"].lower()
        assert "httponly" in cookie
        assert "secure" in cookie
        assert "samesite=lax" in cookie
        assert "max-age=1800" in cookie

        token = result.json()["csrf_token"]
        old_cookie = client.cookies.get(COOKIE_NAME)

        assert client.get("/session").json() == {
            "user_id": str(user_id)
        }

        assert client.post("/protected").status_code == 403

        assert client.post(
            "/protected",
            headers={"X-CSRF-Token": "invalid"},
        ).status_code == 403

        assert client.post(
            "/protected",
            headers={"X-CSRF-Token": token},
        ).status_code == 200

        assert client.post("/logout").status_code == 403

        assert client.post(
            "/logout",
            headers={"X-CSRF-Token": token},
        ).status_code == 204

        assert client.get("/session").status_code == 401

        assert old_cookie is not None

        client.cookies.set(COOKIE_NAME, old_cookie)

        assert client.get("/session").status_code == 401


@pytest.mark.parametrize(
    "environment,request_origin",
    [
        ("production", "https://testserver"),
        ("staging", "https://testserver"),
        (
            "staging",
            "https://pr-123-skillforge-web-preview.trusted-example.workers.dev",
        ),
    ],
)
def test_real_browser_auth_routes(
    monkeypatch, environment, request_origin
):
    from backend.app.api.routes import auth
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "JWT_SECRET_KEY", "test-only-key-" * 4)
    from backend.app.db.models import User
    from backend.app.db.session import get_db
    from backend.app.schemas.auth import AuthResponse

    user_id = uuid4()

    user = User(
        id=user_id,
        email="browser-test@example.com",
        full_name="Browser Test",
        role="user",
        is_active=True,
    )

    from datetime import datetime, timezone

    user.created_at = datetime.now(timezone.utc)

    result = AuthResponse(
        user=auth.UserResponse.model_validate(user),
        token={
            "access_token": "internal-test-token",
            "expires_in": 1800,
        },
    )

    monkeypatch.setattr(
        settings, "PUBLIC_BASE_URL", "https://testserver"
    )
    monkeypatch.setattr(
        auth, "login_user", lambda db, payload: result
    )
    monkeypatch.setattr(
        auth, "register_user", lambda db, payload: result
    )

    db = MagicMock()
    db.get.return_value = user

    app = FastAPI()
    app.include_router(auth.router)
    app.dependency_overrides[get_db] = lambda: db

    prefix = "/api/v1/auth"
    monkeypatch.setattr(settings, "APP_ENV", environment)
    monkeypatch.setattr(
        settings,
        "PREVIEW_ALLOWED_ORIGIN_REGEX",
        (
            r"^https://pr-[0-9]+-skillforge-web-preview"
            r"\.trusted-example\.workers\.dev$"
        ),
    )

    origin = {"Origin": request_origin}

    payload = {
        "email": "browser-test@example.com",
        "password": "TestPassword123!",
    }

    with TestClient(app, base_url="https://testserver") as client:
        assert client.get(prefix + "/session").status_code == 401

        assert client.post(
            prefix + "/browser/login",
            json=payload,
        ).status_code == 403

        response = client.post(
            prefix + "/browser/register",
            json={**payload, "full_name": "Browser Test"},
            headers=origin,
        )

        assert response.status_code == 201
        assert "token" not in response.json()
        assert "access_token" not in response.text

        response = client.post(
            prefix + "/browser/login",
            json=payload,
            headers=origin,
            params={"return_to": "//evil.example"},
        )

        assert response.status_code == 200
        assert response.json()["return_to"] == "/skills/new"

        csrf = response.json()["csrf_token"]
        cookie = client.cookies.get(COOKIE_NAME)

        try:
            assert client.get(prefix + "/session").status_code == 200
            assert client.get(prefix + "/me").status_code == 200

            assert client.get(
                prefix + "/me",
                headers={"Authorization": "Bearer invalid"},
            ).status_code == 401

            assert client.post(
                prefix + "/logout",
                headers=origin,
            ).status_code == 403

            assert client.post(
                prefix + "/logout",
                headers={**origin, "X-CSRF-Token": csrf},
            ).status_code == 204

            assert client.get(prefix + "/session").status_code == 401
        finally:
            from backend.app.core.browser_session import revoke_session

            if cookie:
                revoke_session(auth.redis_connection, cookie)




def test_browser_oauth_callback(monkeypatch):
    from datetime import datetime, timezone

    from starlette.middleware.sessions import SessionMiddleware

    from backend.app.api.routes import auth
    from backend.app.core.config import settings
    from backend.app.db.session import get_db
    from backend.app.schemas.auth import AuthResponse, OAuthUserInfo

    user_id = uuid4()

    result = AuthResponse(
        user={
            "id": user_id,
            "email": "oauth@example.com",
            "full_name": "OAuth User",
            "role": "user",
            "is_active": True,
            "created_at": datetime.now(timezone.utc),
        },
        token={
            "access_token": "private-test-token",
            "expires_in": 1800,
        },
    )

    async def identity(provider, request):
        return OAuthUserInfo(
            provider=provider,
            provider_user_id="test-123",
            email="oauth@example.com",
            email_verified=True,
        )

    monkeypatch.setattr(auth, "get_oauth_identity", identity)
    monkeypatch.setattr(auth, "oauth_user", lambda db, identity: result)
    monkeypatch.setattr(
        settings, "PUBLIC_BASE_URL", "https://testserver"
    )

    redis = MagicMock()
    monkeypatch.setattr(auth, "redis_connection", redis)

    app = FastAPI()
    app.add_middleware(
        SessionMiddleware,
        secret_key="test-only-session-secret",
    )
    app.include_router(auth.router)
    app.dependency_overrides[get_db] = lambda: MagicMock()

    @app.get("/test-flow")
    def flow(request: Request):
        request.session["browser_oauth"] = {
            "provider": "github",
            "state": "test-state",
            "return_to": "/skills/new",
        }
        return {"ok": True}

    with TestClient(app, base_url="https://testserver") as client:
        client.get("/test-flow")

        response = client.get(
            "/api/v1/auth/github/callback?state=test-state",
            follow_redirects=False,
        )

        assert response.status_code == 303
        assert response.headers["location"] == "/skills/new"
        assert COOKIE_NAME in response.headers["set-cookie"]
        assert "httponly" in response.headers["set-cookie"].lower()
        assert "private-test-token" not in response.text

        response = client.get(
            "/api/v1/auth/github/callback",
            follow_redirects=False,
        )

        assert response.status_code == 200
        assert response.json()["token"]["access_token"] == (
            "private-test-token"
        )
