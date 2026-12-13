import json
from backend.tests.database_guard import is_safe_test_database

import os
from uuid import uuid4

import pytest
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
def client(auth_headers_factory, monkeypatch):
    from backend.app.api.routes import benchmark

    monkeypatch.setattr(
        benchmark,
        "ensure_manual_spec_safe",
        lambda spec: {"conditions": [], "usage": {"cost_usd": 0.0, "calls": 0}},
    )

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


def create_task(client, name=None):
    return client.post(
        "/api/v1/benchmark/tasks",
        json={
            "name": name or f"Benchmark {uuid4()}",
            "task_type": "code_generation",
            "description": "Benchmark API test",
            "dataset_version": "v1",
            "config": {"samples": 5},
        },
    )


def test_create_benchmark_task(client):
    response = create_task(client)

    assert response.status_code == 201, response.text
    data = response.json()

    assert data["name"].startswith("Benchmark ")
    assert data["task_type"] == "code_generation"
    assert data["description"] == "Benchmark API test"
    assert data["dataset_version"] == "v1"
    assert data["config"] == {"samples": 5}
    assert data["id"]


def test_list_benchmark_tasks(client):
    created = create_task(client)
    assert created.status_code == 201, created.text

    response = client.get("/api/v1/benchmark/tasks")

    assert response.status_code == 200, response.text
    assert isinstance(response.json(), list)
    assert any(
        task["id"] == created.json()["id"]
        for task in response.json()
    )


def test_duplicate_benchmark_task_returns_409(client):
    name = f"Duplicate Benchmark {uuid4()}"

    first = create_task(client, name)
    second = create_task(client, name)

    assert first.status_code == 201, first.text
    assert second.status_code == 409, second.text


def test_invalid_benchmark_task_returns_422(client):
    response = client.post(
        "/api/v1/benchmark/tasks",
        json={
            "name": "",
            "task_type": "code_generation",
        },
    )

    assert response.status_code == 422


def test_benchmark_requires_authentication(client):
    response = client.post(
        "/api/v1/benchmark/runs",
        headers={"Authorization": ""},
        json={
            "task_id": str(uuid4()),
            "spec_version_id": str(uuid4()),
            "platform": "claude_code",
            "live": True,
        },
    )

    assert response.status_code == 401


def test_benchmark_requires_admin(client):
    from backend.app.core.auth_dependencies import get_current_user
    from backend.app.db.models import User

    user = User(
        id=uuid4(),
        email="be13-test@example.com",
        role="user",
        is_active=True,
    )

    app.dependency_overrides[get_current_user] = lambda: user

    try:
        response = client.post(
            "/api/v1/benchmark/runs",
            json={
                "task_id": str(uuid4()),
                "spec_version_id": str(uuid4()),
                "platform": "claude_code",
                "live": True,
            },
        )

        assert response.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_benchmark_admin_quota(client, monkeypatch):
    from fastapi import HTTPException
    from unittest.mock import Mock

    from backend.app.api.routes import benchmark
    from backend.app.core.auth_dependencies import get_current_user
    from backend.app.db.models import (
        User, Project, SpecVersion, EvaluationTask,
    )
    from backend.app.db.session import get_db

    db = next(app.dependency_overrides[get_db]())

    admin = User(
        id=uuid4(),
        email=f"{uuid4()}@example.com",
        role="admin",
        is_active=True,
    )

    project = Project(name="BE13 Benchmark Quota")
    db.add(project)
    db.flush()

    spec = SpecVersion(
        project_id=project.id,
        version_number=1,
        spec_data={},
    )

    task = EvaluationTask(
        name=f"BE13-{uuid4()}",
        task_type="code_generation",
        config={},
    )

    db.add_all([spec, task])
    db.commit()

    app.dependency_overrides[get_current_user] = lambda: admin

    monkeypatch.setattr(
        benchmark.settings, "EVALUATION_LIVE_ENABLED", True
    )

    quota = Mock(side_effect=HTTPException(
        status_code=429,
        detail="Daily usage quota exceeded.",
        headers={"Retry-After": "60"},
    ))

    enqueue = Mock()

    monkeypatch.setattr(benchmark, "enforce_user_quota", quota)
    monkeypatch.setattr(benchmark.skills_queue, "enqueue", enqueue)

    try:
        response = client.post(
            "/api/v1/benchmark/runs",
            json={
                "task_id": str(task.id),
                "spec_version_id": str(spec.id),
                "platform": "claude_code",
                "live": True,
            },
        )

        assert response.status_code == 429
        assert response.headers["Retry-After"] == "60"

        quota.assert_called_once_with(admin.id)
        enqueue.assert_not_called()

    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.parametrize("status_code", [422, 429, 503])
def test_be14_rejected_benchmark_creates_no_job(
    client, monkeypatch, status_code,
):
    from fastapi import HTTPException
    from unittest.mock import Mock

    from backend.app.api.routes import benchmark
    from backend.app.db.models import (
        Project, SpecVersion, EvaluationTask, EvaluationRun,
    )
    from backend.tests.skillspec_fixtures import load_valid_spec

    db = next(app.dependency_overrides[get_db]())

    project = Project(name=f"BE14 Benchmark {uuid4()}")
    db.add(project)
    db.flush()

    spec = SpecVersion(
        project_id=project.id,
        version_number=1,
        spec_data=json.loads(json.dumps(load_valid_spec(), default=str)),
    )

    task = EvaluationTask(
        name=f"BE14-{uuid4()}",
        task_type="code_generation",
        config={},
    )

    db.add_all([spec, task])
    db.commit()

    runs_before = db.query(EvaluationRun).count()

    monkeypatch.setattr(
        benchmark.settings, "EVALUATION_LIVE_ENABLED", True
    )

    screen = Mock(side_effect=HTTPException(
        status_code=status_code,
        detail="Safety screening rejected.",
    ))

    enqueue = Mock()

    monkeypatch.setattr(
        benchmark,
        "enforce_user_quota",
        Mock(),
    )

    monkeypatch.setattr(
        benchmark,
        "ensure_manual_spec_safe",
        screen,
    )

    monkeypatch.setattr(
        benchmark.skills_queue,
        "enqueue",
        enqueue,
    )

    response = client.post(
        "/api/v1/benchmark/runs",
        json={
            "task_id": str(task.id),
            "spec_version_id": str(spec.id),
            "platform": "claude_code",
            "live": True,
        },
    )

    assert response.status_code == status_code, response.text

    screen.assert_called_once()
    enqueue.assert_not_called()

    db.expire_all()

    assert db.query(EvaluationRun).count() == runs_before


@pytest.mark.parametrize(
    "endpoint",
    ["/api/v1/benchmark/runs", "/api/v1/evaluations"],
)
def test_be22_live_disabled_for_admin(client, monkeypatch, endpoint):
    from unittest.mock import Mock

    from backend.app.api.routes import benchmark
    from backend.app.db.models import (
        EvaluationRun, EvaluationTask, Project, SpecVersion,
    )

    monkeypatch.setattr(
        benchmark.settings, "EVALUATION_LIVE_ENABLED", False
    )

    enqueue = Mock()
    screen = Mock()
    quota = Mock()

    monkeypatch.setattr(benchmark.skills_queue, "enqueue", enqueue)
    monkeypatch.setattr(benchmark, "ensure_manual_spec_safe", screen)
    monkeypatch.setattr(benchmark, "enforce_user_quota", quota)

    db = next(app.dependency_overrides[get_db]())
    project = Project(name=f"BE22-Live-Guard-{uuid4()}")
    db.add(project)
    db.flush()

    spec = SpecVersion(
        project_id=project.id,
        version_number=1,
        spec_data={},
    )

    task = EvaluationTask(
        name=f"BE22-Live-Guard-{uuid4()}",
        task_type="code_generation",
        config={},
    )

    db.add_all([spec, task])
    db.commit()

    before = db.query(EvaluationRun).count()

    response = client.post(
        endpoint,
        json={
            "task_id": str(task.id),
            "spec_version_id": str(spec.id),
            "platform": "claude_code",
            "live": True,
        },
    )

    assert response.status_code == 403, response.text
    assert "Live evaluation is disabled." in response.text

    enqueue.assert_not_called()
    screen.assert_not_called()
    quota.assert_not_called()

    db.expire_all()
    assert db.query(EvaluationRun).count() == before
