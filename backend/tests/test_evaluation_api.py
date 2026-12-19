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




def test_evaluation_project_ownership(admin_client, monkeypatch):
    from backend.app.api.routes import benchmark
    from backend.app.core.auth_dependencies import get_current_user
    from backend.app.db.models import (
        EvaluationTask, Project, SpecVersion, User,
    )
    from backend.app.db.session import get_db

    db = next(app.dependency_overrides[get_db]())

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

    project = Project(
        name=f"BE22-Owner-{uuid4()}",
        owner_id=owner.id,
    )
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
    quota = Mock()

    monkeypatch.setattr(
        benchmark.skills_queue, "enqueue", enqueue,
    )
    monkeypatch.setattr(
        benchmark, "enforce_user_quota", quota,
    )

    payload = {
        "task_id": str(task.id),
        "spec_version_id": str(spec.id),
        "platform": "claude_code",
        "live": False,
    }

    app.dependency_overrides[get_current_user] = lambda: owner

    try:
        response = admin_client.post(
            "/api/v1/evaluations", json=payload,
        )
        assert response.status_code == 202, response.text

        run_id = response.json()["id"]

        quota.assert_called_once_with(owner.id)
        enqueue.assert_called_once()

        response = admin_client.get(
            f"/api/v1/evaluations/{run_id}",
        )
        assert response.status_code == 200

        response = admin_client.get("/api/v1/evaluations")
        assert response.status_code == 200
        assert run_id in [item["id"] for item in response.json()]

        response = admin_client.post(
            "/api/v1/evaluations",
            json={**payload, "live": True},
        )
        assert response.status_code == 403

        response = admin_client.post(
            "/api/v1/evaluations",
            json={**payload, "config": {"concurrency": 8}},
        )
        assert response.status_code == 403

        app.dependency_overrides[get_current_user] = lambda: outsider

        response = admin_client.post(
            "/api/v1/evaluations", json=payload,
        )
        assert response.status_code == 404

        response = admin_client.get(
            f"/api/v1/evaluations/{run_id}",
        )
        assert response.status_code == 404

        response = admin_client.get("/api/v1/evaluations")
        assert response.status_code == 200
        assert run_id not in [item["id"] for item in response.json()]

        response = admin_client.get(
            "/api/v1/evaluations",
            params={"spec_version_id": str(spec.id)},
        )
        assert response.status_code == 404

        enqueue.assert_called_once()
        quota.assert_called_once_with(owner.id)

    finally:
        app.dependency_overrides.pop(get_current_user, None)

    response = admin_client.get(
        f"/api/v1/evaluations/{run_id}",
    )
    assert response.status_code == 200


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


def test_evaluation_tasks_requires_authentication():
    response = client.get("/api/v1/evaluations/tasks")
    assert response.status_code == 401


def test_evaluation_task_discovery(admin_client):
    from backend.app.core.auth_dependencies import get_current_user
    from backend.app.db.models import EvaluationTask, User
    from backend.app.db.session import get_db

    db = next(app.dependency_overrides[get_db]())

    user = User(
        email=f"{uuid4()}@example.com",
        role="user",
        is_active=True,
    )

    task = EvaluationTask(
        name=f"BE22-Discovery-{uuid4()}",
        task_type="code_generation",
        dataset_version="1.0.0",
        config={"concurrency": 2},
    )

    db.add_all([user, task])
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: user

    try:
        response = admin_client.get("/api/v1/evaluations/tasks")
        assert response.status_code == 200, response.text

        item = next(
            row for row in response.json()
            if row["id"] == str(task.id)
        )

        assert item["name"] == task.name
        assert item["dataset_version"] == "1.0.0"
        assert "config" not in item

        response = admin_client.get(
            "/api/v1/evaluations/tasks",
            params={"limit": 0},
        )
        assert response.status_code == 422

        response = admin_client.get("/api/v1/benchmark/tasks")
        assert response.status_code == 403

    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_be22_error_responses_documented():
    paths = app.openapi()["paths"]

    evaluation = paths["/api/v1/evaluations"]["post"]["responses"]
    optimization = paths["/api/v1/optimizations"]["post"]["responses"]

    assert {
        "202", "401", "403", "404", "409", "422", "429", "503"
    }.issubset(evaluation)

    assert {
        "202", "401", "404", "409", "422", "429", "503"
    }.issubset(optimization)

    assert "/api/v1/evaluations/tasks" in paths

def build_coverage_report():
    arm = {
        "rubric_items": 1,
        "passed": 1,
        "pass_rate": 1.0,
        "critical_items": 1,
        "critical_passed": 1,
        "critical_pass_rate": 1.0,
    }

    return {
        "report_type": "benchmark",
        "status": "completed",
        "created": "2026-12-15T10:00:00Z",
        "live": False,
        "dataset": "skillforge-seed-benchmark",
        "dataset_version": "1.0.0",
        "dataset_sha256": "a" * 64,
        "skill": "ai-engineer",
        "skill_instructions_sha256": "b" * 64,
        "review_status": "draft",
        "prompts": {"answer": 2, "judge": 1},
        "models": {"answer": "fake", "judge": "fake"},
        "metrics": {
            "n": 1,
            "completed": 1,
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
            "reason": None,
            "cohen_kappa": None,
            "status": "not_calibrated",
        },
        "usage": {
            "calls": 4,
            "errors": 0,
            "input_tokens": 100,
            "output_tokens": 50,
            "cost_usd": 0.04,
        },
    }


@pytest.mark.parametrize("legacy", [False, True], ids=["new-report", "legacy-report"])
def test_evaluation_report_storage_and_api(admin_client, legacy):
    from backend.app.db.models import (
        EvaluationRun,
        EvaluationTask,
        Project,
        SpecVersion,
    )
    from backend.app.db.session import get_db
    from backend.app.schemas.evaluation_results import EvaluationReport

    db = next(app.dependency_overrides[get_db]())

    report = build_coverage_report()

    if not legacy:
        report["max_cost_usd"] = 2.0
        report["spend"] = {
            "max_cost_usd": 2.0,
            "spent_usd": 0.04,
            "stopped_at_cap": False,
            "stop_reason": None,
        }
        report["models_answered"] = {
            "answer": {"fake": 2},
            "judge": {"fake": 2},
        }

    validated = EvaluationReport.model_validate(report)

    if legacy:
        assert validated.spend is None
        assert validated.models_answered is None
    else:
        assert validated.spend.model_dump() == report["spend"]
        assert validated.models_answered == report["models_answered"]

    project = Project(name=f"BE22-Coverage-{uuid4()}")
    db.add(project)
    db.flush()

    spec = SpecVersion(
        project_id=project.id,
        version_number=1,
        spec_data={},
    )

    task = EvaluationTask(
        name=f"BE22-Coverage-{uuid4()}",
        task_type="code_generation",
        config={},
    )

    db.add_all([spec, task])
    db.flush()

    run = EvaluationRun(
        task_id=task.id,
        spec_version_id=spec.id,
        platform="claude_code",
        status="completed",
        live=False,
        report_data=report,
    )

    db.add(run)
    db.commit()

    run_id = run.id
    db.expire_all()

    saved = db.get(EvaluationRun, run_id)

    assert saved.report_data == report

    response = admin_client.get(f"/api/v1/evaluations/{run_id}")

    assert response.status_code == 200, response.text

    data = response.json()

    assert data["report_available"] is True
    assert data["report_data"]["status"] == "completed"
    assert data["report_data"]["metrics"]["completed"] == 1
    assert data["report_data"]["live"] is False
    assert data["report_data"]["spend"] == report.get("spend")
    assert data["report_data"]["models_answered"] == report.get("models_answered")

    listing = admin_client.get(
        "/api/v1/evaluations",
        params={"spec_version_id": str(spec.id)},
    )

    assert listing.status_code == 200

    item = next(row for row in listing.json() if row["id"] == str(run_id))

    assert item["report_available"] is True
    assert item["report_data"] == data["report_data"]
