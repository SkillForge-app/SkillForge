from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app


@pytest.mark.parametrize(
    "database,redis,expected_status",
    [
        (True, True, 200),
        (False, True, 503),
        (True, False, 503),
        (False, False, 503),
    ],
)
def test_readiness(database, redis, expected_status):
    with patch(
        "backend.app.main.check_readiness",
        return_value={
            "database": database,
            "redis": redis,
        },
    ):
        response = TestClient(app).get("/ready")

    assert response.status_code == expected_status
    assert response.headers["Cache-Control"] == "no-store"

    expected = (
        "ready" if expected_status == 200 else "not_ready"
    )

    assert response.json() == {"status": expected}


def test_health_remains_available():
    with patch(
        "backend.app.main.check_readiness",
        return_value={
            "database": False,
            "redis": False,
        },
    ):
        response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
