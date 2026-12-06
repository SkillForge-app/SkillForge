import os
import subprocess
import sys

import pytest

from fastapi.testclient import TestClient

from backend.app.core.config import settings
from backend.app.main import app


def test_security_headers():
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"

    assert response.headers["Content-Security-Policy"] == (
        "default-src 'none'; frame-ancestors 'none'"
    )


def test_authentication_responses_are_not_cached():
    with TestClient(app) as client:
        response = client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert response.headers["Cache-Control"] == "no-store"


def test_authorized_requests_are_not_cached():
    with TestClient(app) as client:
        response = client.get(
            "/health",
            headers={"Authorization": "Bearer invalid"},
        )

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"


def test_security_headers_on_not_found():
    with TestClient(app) as client:
        response = client.get("/does-not-exist")

    assert response.status_code == 404
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"


def test_docs_follow_debug_configuration():
    expected_status = 200 if settings.DEBUG else 404

    with TestClient(app) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            response = client.get(path)
            assert response.status_code == expected_status


def test_openapi_export_remains_available():
    schema = app.openapi()

    assert "openapi" in schema
    assert "/health" in schema["paths"]
    assert "/api/v1/auth/login" in schema["paths"]


def test_cors_is_not_enabled():
    with TestClient(app) as client:
        response = client.get(
            "/health",
            headers={"Origin": "https://external.example"},
        )

    assert "Access-Control-Allow-Origin" not in response.headers



@pytest.mark.parametrize("debug", ["true", "false"])
def test_docs_in_separate_application_environment(debug):
    env = os.environ.copy()
    env["DEBUG"] = debug

    script = """
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.core.config import settings

expected = 200 if settings.DEBUG else 404

with TestClient(app) as client:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == expected

    assert client.get("/health").status_code == 200

assert "/health" in app.openapi()["paths"]
"""

    result = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
