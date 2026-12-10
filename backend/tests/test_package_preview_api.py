from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app


@pytest.mark.parametrize("endpoint", ["files", "installation"])
def test_preview_requires_authentication(endpoint):
    with TestClient(app) as client:
        response = client.get(
            f"/api/v1/runs/{uuid4()}/{endpoint}"
        )
        assert response.status_code == 401


@pytest.mark.parametrize("endpoint", ["files", "installation"])
def test_preview_openapi_contract(endpoint):
    schema = app.openapi()
    route = schema["paths"][
        f"/api/v1/runs/{{run_id}}/{endpoint}"
    ]["get"]

    assert route["security"]
    assert "200" in route["responses"]
    assert "404" in route["responses"]
    assert "409" in route["responses"]
