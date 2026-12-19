import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.tests.database_guard import is_safe_test_database

DATABASE_URL = os.environ.get("DATABASE_URL", "")

if not is_safe_test_database(DATABASE_URL):
    pytest.skip(
        "Test database required",
        allow_module_level=True,
    )

from backend.app.api.routes import design_runs as routes  # noqa: E402
from backend.app.db.models import Project, Skill, SkillVersion  # noqa: E402
from backend.app.db.session import get_db  # noqa: E402
from backend.app.main import app  # noqa: E402

engine = create_engine(DATABASE_URL, pool_pre_ping=True)


@pytest.fixture
def gap_client(auth_headers_factory, monkeypatch):
    connection = engine.connect()
    transaction = connection.begin()
    db = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db

    monkeypatch.setenv("SKILLFORGE_PIPELINE", "real")
    monkeypatch.setattr(routes, "enforce_user_quota", lambda *a: None)
    monkeypatch.setattr(routes, "load_test_metadata", lambda: {})
    monkeypatch.setattr(routes, "pipeline_dependency", lambda: object())

    analyze = Mock(
        return_value=SimpleNamespace(
            status="ok",
            value={"safety": {"conditions": []}},
            usage={},
        )
    )
    queue = Mock()

    monkeypatch.setattr(routes, "prequeue_analysis", analyze)
    monkeypatch.setattr(routes.skills_queue, "enqueue", queue)

    try:
        with TestClient(app) as client:
            client.headers.update(
                auth_headers_factory(db, role="user")
            )

            response = client.post(
                "/api/v1/projects",
                json={"name": f"Gap test {uuid4()}"},
            )
            assert response.status_code == 201, response.text
            project_id = response.json()["id"]
            project = db.get(Project, UUID(project_id))
            assert project is not None

            spec = json.loads(json.dumps(
                yaml.safe_load(
                    (
                        Path(__file__).parent
                        / "fixtures"
                        / "skillspec.yaml"
                    ).read_text(encoding="utf-8-sig")
                ),
                default=str,
            ))

            skill = Skill(
                user_id=project.owner_id,
                name=f"gap-{uuid4().hex[:12]}",
                is_public=True,
            )
            db.add(skill)
            db.flush()

            version = SkillVersion(
                skill_id=skill.id,
                version_number=1,
                spec_data=spec,
            )
            db.add(version)
            db.commit()

            def gap_result(session, run, pipeline):
                run.gap_result = {
                    "verdict": "exists",
                    "matches": [{
                        "skill_id": str(skill.id),
                        "version_id": str(version.id),
                        "skill": {"name": skill.name},
                        "score": 0.95,
                    }],
                    "exists_threshold": 0.85,
                    "similar_threshold": 0.76,
                    "model": "fixture",
                    "settings_version": "test",
                }
                session.commit()

            monkeypatch.setattr(
                routes,
                "prepare_gap_check",
                gap_result,
            )

            yield (
                client, db, project_id,
                skill, version, analyze, queue,
            )

    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()
        transaction.rollback()
        connection.close()


def start_run(client, project_id, enabled=True):
    response = client.post(
        "/api/v1/design-runs",
        json={
            "project_id": project_id,
            "request": "Build a Python assistant",
            "gap_check_enabled": enabled,
        },
    )
    assert response.status_code == 202, response.text
    return response.json()


def test_legacy_generation_unchanged(gap_client):
    client, _, project_id, _, _, _, queue = gap_client
    run = start_run(client, project_id, False)

    assert run["status"] == "queued"
    queue.assert_called_once()


def test_gap_and_generate(gap_client):
    client, _, project_id, skill, version, analyze, queue = gap_client
    run = start_run(client, project_id)
    assert run["status"] == "awaiting_decision"
    queue.assert_not_called()

    path = f"/api/v1/design-runs/{run['id']}"

    response = client.get(f"{path}/gap-check")
    assert response.status_code == 200, response.text
    match = response.json()["matches"][0]

    assert match["skill_id"] == str(skill.id)
    assert match["version_id"] == str(version.id)
    assert match["spec"] == version.spec_data

    response = client.post(
        f"{path}/decision",
        json={"action": "generate"},
    )

    assert response.status_code == 202, response.text
    assert response.json()["status"] == "queued"
    analyze.assert_called_once()
    queue.assert_called_once()

    duplicate = client.post(
        f"{path}/decision",
        json={"action": "generate"},
    )
    assert duplicate.status_code == 409


@pytest.mark.parametrize("action", ["use_existing", "customize"])
def test_registry_decisions(gap_client, monkeypatch, action):
    client, _, project_id, skill, version, _, queue = gap_client

    screen = Mock(
        return_value={
            "conditions": [],
            "usage": {"cost_usd": 0.01},
        }
    )
    monkeypatch.setattr(
        routes,
        "ensure_manual_spec_safe",
        screen,
    )

    run = start_run(client, project_id)

    payload = {
        "action": action,
        "skill_id": str(skill.id),
        "version_id": str(version.id),
    }

    if action == "customize":
        payload["spec"] = version.spec_data

    response = client.post(
        f"/api/v1/design-runs/{run['id']}/decision",
        json=payload,
    )

    assert response.status_code == 202, response.text
    data = response.json()

    assert data["status"] == "completed"
    assert data["spec_version_id"]
    assert data["gap_decision"]["action"] == action
    assert data["usage"]["cost_usd"] == 0.01
    screen.assert_called_once()
    queue.assert_not_called()


def test_reject_unmatched_version(gap_client):
    client, _, project_id, skill, _, _, queue = gap_client
    run = start_run(client, project_id)

    response = client.post(
        f"/api/v1/design-runs/{run['id']}/decision",
        json={
            "action": "use_existing",
            "skill_id": str(skill.id),
            "version_id": str(uuid4()),
        },
    )

    assert response.status_code == 422
    queue.assert_not_called()


def test_private_source_is_rejected(gap_client):
    client, db, project_id, skill, version, _, _ = gap_client
    run = start_run(client, project_id)

    skill.is_public = False
    db.commit()

    path = f"/api/v1/design-runs/{run['id']}"

    assert client.get(f"{path}/gap-check").status_code == 409

    response = client.post(
        f"{path}/decision",
        json={
            "action": "use_existing",
            "skill_id": str(skill.id),
            "version_id": str(version.id),
        },
    )
    assert response.status_code == 409


def test_clarification_before_gap(gap_client):
    client, _, project_id, _, _, analyze, queue = gap_client

    analyze.return_value = SimpleNamespace(
        status="needs_input",
        value={
            "safety": {"conditions": []},
            "questions": [{
                "id": "q1",
                "text": "Who is the audience?",
                "about": "audience",
            }],
        },
        usage={},
    )

    run = start_run(client, project_id)
    assert run["status"] == "needs_input"

    path = f"/api/v1/design-runs/{run['id']}"

    assert client.get(f"{path}/gap-check").status_code == 409

    analyze.return_value = SimpleNamespace(
        status="ok",
        value={"safety": {"conditions": []}},
        usage={},
    )

    response = client.post(
        f"{path}/answers",
        json={
            "answers": [
                {"question_id": "q1", "text": None}
            ],
        },
    )

    assert response.status_code == 202, response.text
    assert response.json()["status"] == "awaiting_decision"
    assert analyze.call_args.kwargs["answers"] == [
        {"question_id": "q1", "text": None}
    ]
    queue.assert_not_called()


def test_generate_when_gap_unavailable(gap_client, monkeypatch):
    client, _, project_id, _, _, _, queue = gap_client

    def unavailable(db, run, pipeline):
        run.error_code = "gap_check_unavailable"
        db.commit()

    monkeypatch.setattr(
        routes,
        "prepare_gap_check",
        unavailable,
    )

    run = start_run(client, project_id)
    path = f"/api/v1/design-runs/{run['id']}"

    assert client.get(f"{path}/gap-check").status_code == 503

    response = client.post(
        f"{path}/decision",
        json={"action": "generate"},
    )

    assert response.status_code == 202, response.text
    assert response.json()["status"] == "queued"
    queue.assert_called_once()


def test_gap_run_ownership(gap_client, auth_headers_factory):
    client, db, project_id, _, _, _, queue = gap_client
    run = start_run(client, project_id)

    client.headers.update(
        auth_headers_factory(db, role="user")
    )

    path = f"/api/v1/design-runs/{run['id']}"

    assert client.get(
        f"{path}/gap-check"
    ).status_code in {403, 404}

    response = client.post(
        f"{path}/decision",
        json={"action": "generate"},
    )

    assert response.status_code in {403, 404}
    queue.assert_not_called()
