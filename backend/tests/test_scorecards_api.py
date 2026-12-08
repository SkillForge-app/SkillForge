from backend.tests.database_guard import is_safe_test_database

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.db.session import get_db
from backend.app.main import app


DATABASE_URL = os.environ.get("DATABASE_URL", "")

if not is_safe_test_database(DATABASE_URL):
    pytest.skip(
        "Tests require DATABASE_URL pointing to skillforge_test",
        allow_module_level=True,
    )


engine = create_engine(DATABASE_URL, pool_pre_ping=True)


@pytest.fixture
def client(auth_headers_factory):
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")

    def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as test_client:
            test_client.headers.update(
                auth_headers_factory(session, role="admin")
            )
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        session.close()
        transaction.rollback()
        connection.close()


def load_valid_spec():
    path = Path(__file__).parent / "fixtures" / "skillspec.yaml"
    return json.loads(
        json.dumps(
            yaml.safe_load(path.read_text(encoding="utf-8-sig")),
            default=str,
        )
    )


def create_project(client):
    response = client.post(
        "/api/v1/projects",
        json={
            "name": f"Scorecard Test {uuid4()}",
            "description": "Testing scorecard API",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def create_repository(client, project_id):
    response = client.post(
        f"/api/v1/projects/{project_id}/repositories",
        json={
            "provider": "github",
            "repository_url": f"https://github.com/test-owner/repo-{uuid4()}",
            "default_branch": "main",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def create_spec_version(client, project_id):
    response = client.post(
        f"/api/v1/projects/{project_id}/versions",
        json={"spec": load_valid_spec()},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def create_task(client):
    response = client.post(
        "/api/v1/benchmark/tasks",
        json={
            "name": f"Scorecard Benchmark {uuid4()}",
            "task_type": "code_generation",
            "description": "Scorecard API test",
            "dataset_version": "v1",
            "config": {"samples": 5},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def create_run(
    client,
    monkeypatch,
    task_id,
    spec_version_id,
    repository_id,
):
    monkeypatch.setattr(
        "backend.app.api.routes.benchmark.skills_queue.enqueue",
        lambda *args, **kwargs: None,
    )

    monkeypatch.setattr(
        "backend.app.api.routes.benchmark.ensure_manual_spec_safe",
        lambda *args, **kwargs: {
            "conditions": [],
            "usage": {"cost_usd": 0.0, "calls": 0},
        },
    )

    response = client.post(
        "/api/v1/benchmark/runs",
        json={
            "task_id": task_id,
            "spec_version_id": spec_version_id,
            "repository_id": repository_id,
            "platform": "claude_code",
            "live": False,
            "config": {},
        },
    )
    assert response.status_code == 202, response.text
    return response.json()["id"]


def create_scorecard(client, run_id, metrics=None):
    if metrics is None:
        metrics = [
            {
                "metric_name": "accuracy",
                "metric_value": 0.95,
                "details": {"samples": 20},
            },
            {
                "metric_name": "latency",
                "metric_value": 120.5,
                "details": {"unit": "ms"},
            },
        ]

    return client.post(
        f"/api/v1/benchmark/runs/{run_id}/scorecard",
        json={"metrics": metrics},
    )


@pytest.fixture
def scorecard_context(client, monkeypatch):
    project_id = create_project(client)
    repository_id = create_repository(client, project_id)
    spec_version_id = create_spec_version(client, project_id)
    task_id = create_task(client)

    run_id = create_run(
        client,
        monkeypatch,
        task_id,
        spec_version_id,
        repository_id,
    )

    return {
        "project_id": project_id,
        "repository_id": repository_id,
        "spec_version_id": spec_version_id,
        "task_id": task_id,
        "run_id": run_id,
    }


def test_create_scorecard(client, scorecard_context):
    run_id = scorecard_context["run_id"]

    response = create_scorecard(client, run_id)

    assert response.status_code == 200, response.text

    data = response.json()
    assert data["run_id"] == run_id
    assert data["task_id"] == scorecard_context["task_id"]
    assert data["repository_id"] == scorecard_context["repository_id"]
    assert len(data["metrics"]) == 2


def test_get_scorecard(client, scorecard_context):
    run_id = scorecard_context["run_id"]

    created = create_scorecard(client, run_id)
    assert created.status_code == 200, created.text

    response = client.get(
        f"/api/v1/benchmark/runs/{run_id}/scorecard"
    )

    assert response.status_code == 200, response.text
    assert response.json()["run_id"] == run_id
    assert len(response.json()["metrics"]) == 2


def test_update_scorecard_merges_existing_metrics(
    client,
    scorecard_context,
):
    run_id = scorecard_context["run_id"]

    first = create_scorecard(client, run_id)
    assert first.status_code == 200, first.text

    second = create_scorecard(
        client,
        run_id,
        [
            {
                "metric_name": "quality",
                "metric_value": 0.88,
                "details": {"source": "manual"},
            },
            {
                "metric_name": "accuracy",
                "metric_value": 0.97,
                "details": {"samples": 25},
            },
        ],
    )

    assert second.status_code == 200, second.text

    response = client.get(
        f"/api/v1/benchmark/runs/{run_id}/scorecard"
    )

    assert response.status_code == 200, response.text

    metrics = {
        metric["metric_name"]: metric
        for metric in response.json()["metrics"]
    }

    assert "latency" in metrics
    assert "quality" in metrics
    assert metrics["quality"]["metric_value"] == 0.88
    assert metrics["accuracy"]["metric_value"] == 0.97
    assert metrics["accuracy"]["details"] == {"samples": 25}
    assert len(metrics) == 3


def test_list_scorecards(client, scorecard_context):
    run_id = scorecard_context["run_id"]

    created = create_scorecard(client, run_id)
    assert created.status_code == 200, created.text

    response = client.get("/api/v1/benchmark/scorecards")

    assert response.status_code == 200, response.text

    data = response.json()
    assert data["total"] >= 1
    assert any(item["run_id"] == run_id for item in data["items"])


def test_filter_scorecards_by_spec_version(
    client,
    scorecard_context,
):
    context = scorecard_context
    run_id = context["run_id"]

    created = create_scorecard(client, run_id)
    assert created.status_code == 200, created.text

    response = client.get(
        "/api/v1/benchmark/scorecards",
        params={"spec_version_id": context["spec_version_id"]},
    )

    assert response.status_code == 200, response.text
    assert any(item["run_id"] == run_id for item in response.json()["items"])


def test_filter_scorecards_by_task(client, scorecard_context):
    context = scorecard_context
    run_id = context["run_id"]

    created = create_scorecard(client, run_id)
    assert created.status_code == 200, created.text

    response = client.get(
        "/api/v1/benchmark/scorecards",
        params={"task_id": context["task_id"]},
    )

    assert response.status_code == 200, response.text
    assert any(item["run_id"] == run_id for item in response.json()["items"])


def test_filter_scorecards_by_repository(client, scorecard_context):
    context = scorecard_context
    run_id = context["run_id"]

    created = create_scorecard(client, run_id)
    assert created.status_code == 200, created.text

    response = client.get(
        "/api/v1/benchmark/scorecards",
        params={"repo_id": context["repository_id"]},
    )

    assert response.status_code == 200, response.text
    assert any(item["run_id"] == run_id for item in response.json()["items"])


def test_scorecards_pagination(client, scorecard_context):
    run_id = scorecard_context["run_id"]

    created = create_scorecard(client, run_id)
    assert created.status_code == 200, created.text

    response = client.get(
        "/api/v1/benchmark/scorecards",
        params={"limit": 1, "offset": 0},
    )

    assert response.status_code == 200, response.text

    data = response.json()
    assert data["limit"] == 1
    assert data["offset"] == 0
    assert len(data["items"]) <= 1
    assert data["total"] >= 1


def test_scorecard_not_found(client):
    response = client.get(
        f"/api/v1/benchmark/runs/{uuid4()}/scorecard"
    )

    assert response.status_code == 404


def test_filters_and_pagination_with_multiple_runs(
    client,
    monkeypatch,
    scorecard_context,
):
    first_context = scorecard_context

    first_created = create_scorecard(
        client,
        first_context["run_id"],
    )
    assert first_created.status_code == 200, first_created.text

    second_project_id = create_project(client)
    second_repository_id = create_repository(client, second_project_id)
    second_spec_version_id = create_spec_version(
        client,
        second_project_id,
    )
    second_task_id = create_task(client)

    second_run_id = create_run(
        client,
        monkeypatch,
        second_task_id,
        second_spec_version_id,
        second_repository_id,
    )

    second_created = create_scorecard(client, second_run_id)
    assert second_created.status_code == 200, second_created.text

    by_spec = client.get(
        "/api/v1/benchmark/scorecards",
        params={"spec_version_id": second_spec_version_id},
    )
    assert by_spec.status_code == 200, by_spec.text
    assert [item["run_id"] for item in by_spec.json()["items"]] == [
        second_run_id
    ]

    by_task = client.get(
        "/api/v1/benchmark/scorecards",
        params={"task_id": second_task_id},
    )
    assert by_task.status_code == 200, by_task.text
    assert [item["run_id"] for item in by_task.json()["items"]] == [
        second_run_id
    ]

    by_repository = client.get(
        "/api/v1/benchmark/scorecards",
        params={"repo_id": second_repository_id},
    )
    assert by_repository.status_code == 200, by_repository.text
    assert [item["run_id"] for item in by_repository.json()["items"]] == [
        second_run_id
    ]

    first_page = client.get(
        "/api/v1/benchmark/scorecards",
        params={"limit": 1, "offset": 0},
    )
    second_page = client.get(
        "/api/v1/benchmark/scorecards",
        params={"limit": 1, "offset": 1},
    )

    assert first_page.status_code == 200, first_page.text
    assert second_page.status_code == 200, second_page.text

    first_ids = [item["run_id"] for item in first_page.json()["items"]]
    second_ids = [item["run_id"] for item in second_page.json()["items"]]

    assert len(first_ids) == 1
    assert len(second_ids) == 1
    assert first_ids[0] != second_ids[0]
    assert first_page.json()["total"] == 2
    assert second_page.json()["total"] == 2


def test_scorecard_rejects_duplicate_metric_names(
    client,
    scorecard_context,
):
    run_id = scorecard_context["run_id"]

    response = create_scorecard(
        client,
        run_id,
        [
            {
                "metric_name": "accuracy",
                "metric_value": 0.95,
                "details": {},
            },
            {
                "metric_name": "accuracy",
                "metric_value": 0.90,
                "details": {},
            },
        ],
    )

    assert response.status_code == 422