from uuid import uuid4

import pytest
from backend.app.core.auth_dependencies import get_current_user
from backend.app.db.models import (
    EvaluationRun,
    EvaluationTask,
    OptimizationRun,
    Project,
    SpecVersion,
    User,
)
from backend.app.db.session import get_db
from backend.app.main import app
from backend.tests import test_benchmark_api
from fastapi.testclient import TestClient

client = TestClient(app)
benchmark_client = test_benchmark_api.client


@pytest.fixture(name="admin_client")
def benchmark_admin_client(request):
    return request.getfixturevalue("benchmark_client")


@pytest.fixture
def baseline(admin_client):
    db = next(app.dependency_overrides[get_db]())

    project = Project(name=f"BE22-Optimization-{uuid4()}")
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
    db.flush()

    evaluation = EvaluationRun(
        task_id=task.id,
        spec_version_id=spec.id,
        platform="claude_code",
        status="completed",
        report_data={"score": 0.75},
    )

    db.add(evaluation)
    db.commit()

    return db, spec, evaluation


def test_optimization_endpoints_registered():
    paths = app.openapi()["paths"]

    assert "post" in paths["/api/v1/optimizations"]
    assert "get" in paths["/api/v1/optimizations"]
    assert "get" in paths["/api/v1/optimizations/{run_id}"]


def test_optimization_requires_authentication():
    assert client.get("/api/v1/optimizations").status_code in (401, 403)

    response = client.post("/api/v1/optimizations", json={})
    assert response.status_code in (401, 403)

    response = client.get(f"/api/v1/optimizations/{uuid4()}")
    assert response.status_code in (401, 403)


def test_optimization_requires_admin(admin_client):
    user = User(
        id=uuid4(),
        email=f"{uuid4()}@example.com",
        role="user",
        is_active=True,
    )

    app.dependency_overrides[get_current_user] = lambda: user

    try:
        assert admin_client.get(
            "/api/v1/optimizations"
        ).status_code == 403

        response = admin_client.post(
            "/api/v1/optimizations",
            json={
                "spec_version_id": str(uuid4()),
                "evaluation_run_id": str(uuid4()),
            },
        )
        assert response.status_code == 403

        response = admin_client.get(
            f"/api/v1/optimizations/{uuid4()}"
        )
        assert response.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_missing_optimization_run(admin_client):
    response = admin_client.get(
        f"/api/v1/optimizations/{uuid4()}"
    )
    assert response.status_code == 404


def test_missing_spec_version(admin_client):
    response = admin_client.post(
        "/api/v1/optimizations",
        json={
            "spec_version_id": str(uuid4()),
            "evaluation_run_id": str(uuid4()),
        },
    )
    assert response.status_code == 404


def test_missing_evaluation(admin_client, baseline):
    _, spec, _ = baseline

    response = admin_client.post(
        "/api/v1/optimizations",
        json={
            "spec_version_id": str(spec.id),
            "evaluation_run_id": str(uuid4()),
        },
    )
    assert response.status_code == 404


def test_incomplete_evaluation(admin_client, baseline):
    db, spec, evaluation = baseline

    evaluation.status = "running"
    db.commit()

    response = admin_client.post(
        "/api/v1/optimizations",
        json={
            "spec_version_id": str(spec.id),
            "evaluation_run_id": str(evaluation.id),
        },
    )
    assert response.status_code == 409


def test_mismatched_spec_version(admin_client, baseline):
    db, spec, evaluation = baseline

    other_spec = SpecVersion(
        project_id=spec.project_id,
        version_number=2,
        spec_data={},
    )

    db.add(other_spec)
    db.commit()

    response = admin_client.post(
        "/api/v1/optimizations",
        json={
            "spec_version_id": str(other_spec.id),
            "evaluation_run_id": str(evaluation.id),
        },
    )
    assert response.status_code == 409


def test_missing_evaluation_report(admin_client, baseline):
    db, spec, evaluation = baseline

    evaluation.report_data = None
    db.commit()

    response = admin_client.post(
        "/api/v1/optimizations",
        json={
            "spec_version_id": str(spec.id),
            "evaluation_run_id": str(evaluation.id),
        },
    )
    assert response.status_code == 409


def test_optimizer_unavailable(admin_client, baseline):
    _, spec, evaluation = baseline

    response = admin_client.post(
        "/api/v1/optimizations",
        json={
            "spec_version_id": str(spec.id),
            "evaluation_run_id": str(evaluation.id),
        },
    )

    assert response.status_code == 503

    listing = admin_client.get(
        "/api/v1/optimizations",
        params={"spec_version_id": str(spec.id)},
    )

    assert listing.status_code == 200
    assert listing.json() == []


def test_optimization_tracking(admin_client, baseline):
    db, spec, evaluation = baseline

    run = OptimizationRun(
        spec_version_id=spec.id,
        evaluation_run_id=evaluation.id,
        status="queued",
    )

    db.add(run)
    db.commit()

    response = admin_client.get(
        f"/api/v1/optimizations/{run.id}"
    )

    assert response.status_code == 200
    assert response.json()["id"] == str(run.id)
    assert response.json()["status"] == "queued"

    listing = admin_client.get(
        "/api/v1/optimizations",
        params={
            "spec_version_id": str(spec.id),
            "limit": 10,
            "offset": 0,
        },
    )

    assert listing.status_code == 200
    assert any(
        item["id"] == str(run.id)
        for item in listing.json()
    )


def test_invalid_optimization_pagination(admin_client):
    for params in (
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
    ):
        response = admin_client.get(
            "/api/v1/optimizations",
            params=params,
        )
        assert response.status_code == 422
