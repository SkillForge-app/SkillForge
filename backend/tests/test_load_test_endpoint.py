import pytest
from fastapi.testclient import TestClient

from backend.app.main import app


@pytest.fixture
def safe_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("SKILLFORGE_LOAD_TEST", "1")
    monkeypatch.setenv("SKILLFORGE_PIPELINE", "fake")
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "fake")


def test_safe_server_accepted(safe_environment):
    response = TestClient(app).get("/internal/load-test-safety")

    assert response.status_code == 200
    assert response.json() == {
        "load_test": True,
        "fake_ai": True,
    }


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("APP_ENV", "production"),
        ("APP_ENV", "development"),
        ("SKILLFORGE_LOAD_TEST", "0"),
        ("SKILLFORGE_PIPELINE", "real"),
        ("SKILLFORGE_LLM_BACKEND", "real"),
    ],
)
def test_unsafe_server_rejected(
    safe_environment, monkeypatch, key, value
):
    monkeypatch.setenv(key, value)

    response = TestClient(app).get("/internal/load-test-safety")

    assert response.status_code == 404


@pytest.mark.parametrize(
    "key",
    [
        "APP_ENV",
        "SKILLFORGE_LOAD_TEST",
        "SKILLFORGE_PIPELINE",
        "SKILLFORGE_LLM_BACKEND",
    ],
)
def test_missing_configuration_rejected(
    safe_environment, monkeypatch, key
):
    monkeypatch.delenv(key)

    response = TestClient(app).get("/internal/load-test-safety")

    assert response.status_code == 404


def test_internal_endpoint_hidden_from_openapi():
    assert "/internal/load-test-safety" not in app.openapi()["paths"]
