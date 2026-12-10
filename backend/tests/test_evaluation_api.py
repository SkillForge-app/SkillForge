from unittest.mock import Mock
from uuid import uuid4

import pytest
from backend.app.main import app
from backend.tests import test_benchmark_api
from fastapi.testclient import TestClient

client = TestClient(app)


@pytest.fixture(name="admin_client")
def benchmark_admin_client(request):
    return request.getfixturevalue("benchmark_client")


benchmark_client = test_benchmark_api.client



def test_evaluation_endpoints_registered():
    paths = app.openapi()["paths"]

    assert "/api/v1/evaluations" in paths
    assert "post" in paths["/api/v1/evaluations"]
    assert "get" in paths["/api/v1/evaluations"]

    assert "/api/v1/evaluations/{run_id}" in paths
    assert "get" in paths["/api/v1/evaluations/{run_id}"]


def test_evaluation_create_requires_authentication():
    response = client.post("/api/v1/evaluations", json={})

    assert response.status_code in (401, 403)


def test_evaluation_list_requires_authentication():
    response = client.get("/api/v1/evaluations")

    assert response.status_code in (401, 403)


def test_evaluation_details_requires_authentication():
    response = client.get(
        "/api/v1/evaluations/00000000-0000-0000-0000-000000000001"
    )

    assert response.status_code in (401, 403)


def test_evaluation_create_documents_accepted_status():
    operation = app.openapi()["paths"]["/api/v1/evaluations"]["post"]

    assert "202" in operation["responses"]




def test_evaluation_requires_admin(admin_client):
    from backend.app.core.auth_dependencies import get_current_user
    from backend.app.db.models import User

    user = User(
        id=uuid4(),
        email=f"{uuid4()}@example.com",
        role="user",
        is_active=True,
    )

    app.dependency_overrides[get_current_user] = lambda: user

    try:
        response = admin_client.post(
            "/api/v1/evaluations",
            json={
                "task_id": str(uuid4()),
                "spec_version_id": str(uuid4()),
                "platform": "claude_code",
                "live": False,
            },
        )

        assert response.status_code == 403

        response = admin_client.get("/api/v1/evaluations")
        assert response.status_code == 403

        response = admin_client.get(
            f"/api/v1/evaluations/{uuid4()}"
        )
        assert response.status_code == 403

    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_evaluation_missing_run_returns_404(admin_client):
    response = admin_client.get(
        f"/api/v1/evaluations/{uuid4()}"
    )

    assert response.status_code == 404


def test_evaluation_missing_task_returns_404(admin_client):
    response = admin_client.post(
        "/api/v1/evaluations",
        json={
            "task_id": str(uuid4()),
            "spec_version_id": str(uuid4()),
            "platform": "claude_code",
            "live": False,
        },
    )

    assert response.status_code == 404


def test_evaluation_invalid_pagination(admin_client):
    for params in (
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
    ):
        response = admin_client.get(
            "/api/v1/evaluations",
            params=params,
        )

        assert response.status_code == 422


def test_evaluation_create_and_track(admin_client, monkeypatch):
    from backend.app.api.routes import benchmark
    from backend.app.db.models import (
        EvaluationTask,
        Project,
        SpecVersion,
    )
    from backend.app.db.session import get_db

    db = next(app.dependency_overrides[get_db]())

    project = Project(name=f"BE22-{uuid4()}")
    db.add(project)
    db.flush()

    spec = SpecVersion(
        project_id=project.id,
        version_number=1,
        spec_data={},
    )

    task = EvaluationTask(
        name=f"BE22-{uuid4()}",
        task_type="code_generation",
        config={},
    )

    db.add_all([spec, task])
    db.commit()

    enqueue = Mock()

    monkeypatch.setattr(
        benchmark.skills_queue,
        "enqueue",
        enqueue,
    )

    monkeypatch.setattr(
        benchmark,
        "enforce_user_quota",
        Mock(),
    )

    response = admin_client.post(
        "/api/v1/evaluations",
        json={
            "task_id": str(task.id),
            "spec_version_id": str(spec.id),
            "platform": "claude_code",
            "live": False,
        },
    )

    assert response.status_code == 202, response.text

    data = response.json()
    run_id = data["id"]

    assert data["status"] == "queued"
    enqueue.assert_called_once()

    details = admin_client.get(
        f"/api/v1/evaluations/{run_id}"
    )

    assert details.status_code == 200
    assert details.json()["id"] == run_id

    listing = admin_client.get(
        "/api/v1/evaluations",
        params={
            "spec_version_id": str(spec.id),
            "limit": 10,
            "offset": 0,
        },
    )

    assert listing.status_code == 200
    assert any(
        item["id"] == run_id
        for item in listing.json()
    )

    empty_page = admin_client.get(
        "/api/v1/evaluations",
        params={
            "spec_version_id": str(spec.id),
            "limit": 10,
            "offset": 100,
        },
    )

    assert empty_page.status_code == 200
    assert empty_page.json() == []
