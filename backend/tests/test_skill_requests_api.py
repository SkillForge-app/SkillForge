import os
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.core.auth_dependencies import get_current_user
from backend.app.db.models import SkillRequest, User
from backend.app.db.session import get_db
from backend.app.main import app
from backend.app.pipeline.outcome import StepOutcome
from backend.app.services import skill_requests
from backend.tests.pipeline_stubs import (
    ScriptedPipeline,
    analyzed,
    ok,
)


URL = os.environ.get("DATABASE_URL", "")
BASE = "/api/v1/skills/requests"

pytestmark = pytest.mark.skipif(
    not URL.endswith(
        ("/skillforge_test", "/skillforge_be05_test", "/skillforge_be13_test")
    ),
    reason="Dedicated test database required",
)


@pytest.fixture
def setup(monkeypatch):
    engine = create_engine(URL)

    with engine.connect() as connection:
        transaction = connection.begin()
        db = Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
        )

        owner = User(
            email=f"{uuid4()}@example.com",
            full_name="Test User",
            role="user",
        )
        other = User(
            email=f"{uuid4()}@example.com",
            full_name="Other User",
            role="user",
        )

        db.add_all([owner, other])
        db.commit()

        pipeline = ScriptedPipeline(
            analyze=StepOutcome(
                step="analyze",
                status="needs_input",
                value=analyzed(questions=True),
            ),
            clarify=ok("clarify", analyzed()),
        )

        monkeypatch.setattr(
            skill_requests,
            "get_pipeline",
            lambda: pipeline,
        )

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = lambda: owner

        try:
            with TestClient(app) as client:
                yield client, db, owner, other, pipeline
        finally:
            app.dependency_overrides.pop(get_db, None)
            app.dependency_overrides.pop(get_current_user, None)
            db.close()
            transaction.rollback()

    engine.dispose()


def create_request(client):
    response = client.post(
        BASE,
        json={
            "request": "I need a Python assistant",
            "targets": ["claude", "codex"],
        },
    )

    assert response.status_code == 201, response.text
    return response.json()


def test_create_read_and_persistence(setup):
    client, db, owner, _, pipeline = setup
    data = create_request(client)

    assert data["status"] == "needs_input"
    assert len(data["questions"]) == 3
    assert data["user_id"] == str(owner.id)

    response = client.get(f"{BASE}/{data['id']}")
    assert response.status_code == 200
    assert response.json() == data

    db.expire_all()
    stored = db.get(SkillRequest, UUID(data["id"]))

    assert stored is not None
    assert stored.analyzed is not None
    assert stored.request_text == "I need a Python assistant"
    assert pipeline.steps == ["analyze"]


def test_submit_answers(setup):
    client, db, _, _, pipeline = setup
    data = create_request(client)
    url = f"{BASE}/{data['id']}/answers"

    answers = [
        {"question_id": "q1", "text": "Python"},
        {"question_id": "q2", "text": None},
    ]

    response = client.post(url, json={"answers": answers})

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ready"
    assert response.json()["answers"] == answers

    db.expire_all()
    stored = db.get(SkillRequest, UUID(data["id"]))

    assert stored is not None
    assert stored.answers == answers
    assert stored.status == "ready"
    assert pipeline.steps == ["analyze", "clarify"]

    assert client.post(
        url, json={"answers": answers}
    ).status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {"request": ""},
        {"request": "   "},
        {"request": "x" * 4001},
        {"request": "Valid", "targets": []},
        {"request": "Valid", "targets": ["invalid"]},
        {},
    ],
)
def test_invalid_request(setup, payload):
    client, _, _, _, _ = setup
    response = client.post(BASE, json=payload)

    assert response.status_code == 422
    assert response.json()["detail"]


def test_unknown_question(setup):
    client, _, _, _, _ = setup
    data = create_request(client)

    response = client.post(
        f"{BASE}/{data['id']}/answers",
        json={
            "answers": [
                {"question_id": "q5", "text": "Unknown"}
            ]
        },
    )

    assert response.status_code == 422


def test_duplicate_answers(setup):
    client, _, _, _, _ = setup
    data = create_request(client)

    response = client.post(
        f"{BASE}/{data['id']}/answers",
        json={
            "answers": [
                {"question_id": "q1", "text": "A"},
                {"question_id": "q1", "text": "B"},
            ]
        },
    )

    assert response.status_code == 422


def test_ownership(setup):
    client, _, _, other, _ = setup
    data = create_request(client)

    app.dependency_overrides[get_current_user] = lambda: other

    assert client.get(
        f"{BASE}/{data['id']}"
    ).status_code == 404

    assert client.post(
        f"{BASE}/{data['id']}/answers",
        json={"answers": []},
    ).status_code == 404


def test_authentication_required(setup):
    client, _, _, _, _ = setup

    app.dependency_overrides.pop(get_current_user)

    response = client.post(
        BASE,
        json={"request": "Python assistant"},
    )

    assert response.status_code == 401


def test_missing_request(setup):
    client, _, _, _, _ = setup

    assert client.get(
        f"{BASE}/{uuid4()}"
    ).status_code == 404


def test_no_questions_required(setup):
    client, _, _, _, pipeline = setup

    pipeline.outcomes["analyze"] = ok(
        "analyze", analyzed()
    )

    response = client.post(
        BASE,
        json={"request": "Python assistant"},
    )

    assert response.status_code == 201
    assert response.json()["status"] == "ready"
    assert response.json()["questions"] == []
