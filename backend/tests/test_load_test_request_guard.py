import pytest
from fastapi.testclient import TestClient

from backend.app.main import app


@pytest.mark.parametrize(
    ("enabled", "pipeline", "llm", "environment", "expected"),
    [
        ("1", "fake", "fake", "test", 200),
        ("0", "fake", "fake", "test", 503),
        ("1", "real", "fake", "test", 503),
        ("1", "fake", "real", "test", 503),
        ("1", "fake", "fake", "production", 503),
    ],
)
def test_marked_request_guard(
    monkeypatch, enabled, pipeline, llm, environment, expected
):
    monkeypatch.setenv("SKILLFORGE_LOAD_TEST", enabled)
    monkeypatch.setenv("SKILLFORGE_PIPELINE", pipeline)
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", llm)
    monkeypatch.setenv("APP_ENV", environment)

    response = TestClient(app).get(
        "/health",
        headers={"X-SkillForge-Load-Test": "1"},
    )

    assert response.status_code == expected


def test_normal_request_is_not_blocked(monkeypatch):
    monkeypatch.delenv("SKILLFORGE_LOAD_TEST", raising=False)

    response = TestClient(app).get("/health")

    assert response.status_code == 200
