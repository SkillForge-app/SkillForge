from fastapi.testclient import TestClient

from backend.app.core.config import settings
from backend.app.main import app


def test_health_endpoint() -> None:
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200

    assert response.json() == {
        "status": "healthy",
        "version": settings.APP_VERSION,
    }