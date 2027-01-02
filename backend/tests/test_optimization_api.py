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


def valid_evaluation_report():
    arm = {
        "rubric_items": 8,
        "passed": 6,
        "pass_rate": 0.75,
        "critical_items": 4,
        "critical_passed": 3,
        "critical_pass_rate": 0.75,
    }

    return {
        "report_type": "benchmark",
        "status": "completed",
        "created": "2026-01-01T00:00:00Z",
        "live": False,
        "dataset": "skillforge-seed-benchmark",
        "dataset_version": "1.0.0",
        "dataset_sha256": "b" * 64,
        "skill": "ai-engineer",
        "skill_instructions_sha256": "a" * 64,
        "instructions_hash": "a" * 64,
        "platform": "claude_code",
        "review_status": "needs_review",
        "prompts": {"evaluation/answer": 1},
        "models": {"answer": "fake"},
        "metrics": {
            "n": 8,
            "completed": 8,
            "with_skill": dict(arm),
            "without_skill": dict(arm),
            "uplift": 0.0,
            "errors": {},
        },
        "calibration": {
            "n": 0,
            "matches": 0,
            "agreement": None,
            "threshold": 0.8,
            "passed": False,
            "reason": "Fake mode",
            "cohen_kappa": None,
            "status": "not_calibrated",
        },
        "usage": {
            "calls": 16,
            "errors": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
        },
    }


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
        instructions_hash="a" * 64,
        live=False,
        report_data=valid_evaluation_report(),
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


def test_optimization_project_ownership(admin_client, baseline):
    db, spec, evaluation = baseline

    owner = User(
        email=f"{uuid4()}@example.com",
        role="user",
        is_active=True,
    )

    outsider = User(
        email=f"{uuid4()}@example.com",
        role="user",
        is_active=True,
    )

    db.add_all([owner, outsider])
    db.flush()

    project = db.get(Project, spec.project_id)
    project.owner_id = owner.id

    run = OptimizationRun(
        spec_version_id=spec.id,
        evaluation_run_id=evaluation.id,
        status="queued",
    )

    db.add(run)
    db.commit()

    run_id = str(run.id)

    payload = {
        "spec_version_id": str(spec.id),
        "evaluation_run_id": str(evaluation.id),
    }

    app.dependency_overrides[get_current_user] = lambda: owner

    try:
        response = admin_client.get(
            f"/api/v1/optimizations/{run_id}",
        )
        assert response.status_code == 200

        response = admin_client.get("/api/v1/optimizations")
        assert response.status_code == 200
        assert run_id in [item["id"] for item in response.json()]

        response = admin_client.get(
            "/api/v1/optimizations",
            params={"spec_version_id": str(spec.id)},
        )
        assert response.status_code == 200
        assert run_id in [item["id"] for item in response.json()]

        app.dependency_overrides[get_current_user] = lambda: outsider

        response = admin_client.post(
            "/api/v1/optimizations", json=payload,
        )
        assert response.status_code == 404

        response = admin_client.get(
            f"/api/v1/optimizations/{run_id}",
        )
        assert response.status_code == 404

        response = admin_client.get("/api/v1/optimizations")
        assert response.status_code == 200
        assert run_id not in [item["id"] for item in response.json()]

        response = admin_client.get(
            "/api/v1/optimizations",
            params={"spec_version_id": str(spec.id)},
        )
        assert response.status_code == 404

    finally:
        app.dependency_overrides.pop(get_current_user, None)

    response = admin_client.get(
        f"/api/v1/optimizations/{run_id}",
    )
    assert response.status_code == 200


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


@pytest.mark.parametrize(
    "report_status",
    ["completed_with_errors", "failed", "running", None],
)
def test_optimization_rejects_incomplete_report(
    admin_client, baseline, report_status,
):
    db, spec, evaluation = baseline

    evaluation.report_data = {
        "status": report_status,
        "score": 0.75,
    }
    db.commit()

    response = admin_client.post(
        "/api/v1/optimizations",
        json={
            "spec_version_id": str(spec.id),
            "evaluation_run_id": str(evaluation.id),
        },
    )

    assert response.status_code == 409, response.text


def test_owner_can_create_optimization(
    admin_client, baseline, monkeypatch,
):
    from unittest.mock import Mock

    from backend.app.api.routes import optimizations
    from backend.app.core.config import settings
    from backend.app.pipeline import optimization_adapter
    from backend.app.queues import skills_queue

    db, spec, evaluation = baseline

    owner = User(
        email=f"{uuid4()}@example.com",
        role="user",
        is_active=True,
    )

    db.add(owner)
    db.flush()

    project = db.get(Project, spec.project_id)
    project.owner_id = owner.id
    db.commit()

    enqueue = Mock()
    quota = Mock()

    monkeypatch.setattr(
        settings, "OPTIMIZATION_ENABLED", True,
    )
    monkeypatch.setattr(
        optimization_adapter,
        "optimizer_available",
        lambda: True,
    )
    monkeypatch.setattr(
        skills_queue, "enqueue", enqueue,
    )
    monkeypatch.setattr(
        optimizations, "enforce_user_quota", quota,
    )

    app.dependency_overrides[get_current_user] = lambda: owner

    try:
        response = admin_client.post(
            "/api/v1/optimizations",
            json={
                "spec_version_id": str(spec.id),
                "evaluation_run_id": str(evaluation.id),
            },
        )

        assert response.status_code == 202, response.text

        data = response.json()

        assert data["status"] == "queued"
        assert data["best_spec_version_id"] is None
        assert data["config"]["mode"] == "fake"

        quota.assert_called_once_with(owner.id)
        enqueue.assert_called_once()

        details = admin_client.get(
            f"/api/v1/optimizations/{data['id']}"
        )

        assert details.status_code == 200
        assert details.json()["id"] == data["id"]

    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_legacy_evaluation_report_remains_accessible(
    admin_client, baseline,
):
    db, _, evaluation = baseline

    evaluation.report_data = {
        "status": "completed",
        "score": 0.75,
    }
    db.commit()

    original_report = dict(evaluation.report_data)

    response = admin_client.get(
        f"/api/v1/evaluations/{evaluation.id}"
    )

    assert response.status_code == 200, response.text

    data = response.json()

    assert data["status"] == "completed"
    assert data["report_data"] is None
    assert data["report_available"] is False

    db.refresh(evaluation)

    assert evaluation.report_data == original_report


@pytest.mark.parametrize(
    "case",
    [
        "legacy",
        "missing_hash",
        "wrong_hash",
        "partial_metrics",
        "empty_metrics",
        "mode_mismatch",
    ],
)
def test_optimization_rejects_invalid_baseline(
    admin_client, baseline, case,
):
    db, spec, evaluation = baseline

    report = valid_evaluation_report()

    if case == "legacy":
        report = {"status": "completed", "score": 0.75}
    elif case == "missing_hash":
        evaluation.instructions_hash = None
    elif case == "wrong_hash":
        report["instructions_hash"] = "c" * 64
    elif case == "partial_metrics":
        report["metrics"]["completed"] = 7
    elif case == "empty_metrics":
        report["metrics"]["n"] = 0
        report["metrics"]["completed"] = 0
    elif case == "mode_mismatch":
        report["live"] = True

    evaluation.report_data = report
    db.commit()

    response = admin_client.post(
        "/api/v1/optimizations",
        json={
            "spec_version_id": str(spec.id),
            "evaluation_run_id": str(evaluation.id),
        },
    )

    assert response.status_code == 409, response.text

    listing = admin_client.get(
        "/api/v1/optimizations",
        params={"spec_version_id": str(spec.id)},
    )

    assert listing.status_code == 200
    assert listing.json() == []
