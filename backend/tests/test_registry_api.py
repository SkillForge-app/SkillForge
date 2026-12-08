import json
from uuid import uuid4

import pytest
from backend.tests.database_guard import is_safe_test_database
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.core.auth_dependencies import get_current_user
from backend.app.db.models import User
from backend.app.db.session import engine, get_db
from backend.app.main import app
from backend.app.api.routes import registry as routes
from backend.app.services import registry
from backend.tests.skillspec_fixtures import load_valid_spec

BASE = "/api/v1/registry/skills"




pytestmark = pytest.mark.skipif(
    not is_safe_test_database(
        engine.url.render_as_string(hide_password=False)
    ),
    reason="Dedicated test database required",
)


def fake_embedding(value, *, query=False):
    return [1.0] + [0.0] * 383


@pytest.fixture
def setup(monkeypatch):
    with engine.connect() as connection:
        transaction = connection.begin()

        db = Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
        )

        owner = User(
            email=f"{uuid4()}@example.com",
            full_name="Registry Owner",
            role="user",
        )

        other = User(
            email=f"{uuid4()}@example.com",
            full_name="Other User",
            role="user",
        )

        db.add_all([owner, other])
        db.commit()

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_current_user] = lambda: owner

        monkeypatch.setattr(
            registry, "embed_text", fake_embedding
        )

        monkeypatch.setattr(
            routes, "embed_text", fake_embedding
        )

        try:
            with TestClient(app) as client:
                yield client, db, owner, other
        finally:
            app.dependency_overrides.pop(get_db, None)
            app.dependency_overrides.pop(get_current_user, None)

            db.close()
            transaction.rollback()


def payload(name=None, version="1.0"):
    spec = json.loads(
        json.dumps(load_valid_spec(), default=str)
    )

    spec["skill"]["name"] = (
        name or f"test-{uuid4().hex[:12]}"
    )

    spec["skill"]["version"] = version

    return {"spec": spec}


def create(client, data=None):
    response = client.post(
        BASE,
        json=data or payload(),
    )

    assert response.status_code == 201, response.text
    return response.json()


def publish(client, skill_id):
    response = client.post(
        f"{BASE}/{skill_id}/publish"
    )

    assert response.status_code == 200, response.text
    return response.json()


def test_create_private_skill(setup):
    client, _, _, _ = setup

    skill = create(client)

    assert skill["is_public"] is False

    response = client.get(BASE)

    assert response.status_code == 200
    assert skill["id"] not in {
        item["id"] for item in response.json()
    }


def test_owner_can_read_skill(setup):
    client, _, _, _ = setup
    skill = create(client)

    response = client.get(f"{BASE}/{skill['id']}")

    assert response.status_code == 200


def test_private_skill_access_denied(setup):
    client, _, _, other = setup
    skill = create(client)

    app.dependency_overrides[get_current_user] = lambda: other

    assert client.get(
        f"{BASE}/{skill['id']}"
    ).status_code == 404

    assert client.post(
        f"{BASE}/{skill['id']}/publish"
    ).status_code == 404

    assert client.get(
        f"{BASE}/{skill['id']}/versions"
    ).status_code == 404


def test_authentication_required(setup):
    client, _, _, _ = setup

    app.dependency_overrides.pop(get_current_user)

    assert client.post(
        BASE, json=payload()
    ).status_code == 401


def test_publish_and_embedding(setup):
    client, db, _, _ = setup
    skill = create(client)

    result = publish(client, skill["id"])

    assert result["is_public"] is True

    row = db.execute(
        text("""
            SELECT embedding_model,
                   vector_dims(embedding) AS dims
            FROM skill_registry_embeddings
            WHERE skill_id = :skill_id
        """),
        {"skill_id": skill["id"]},
    ).mappings().one()

    assert row["dims"] == 384

    assert row["embedding_model"] == (
        "local/BAAI/bge-small-en-v1.5"
    )


def test_publish_idempotent(setup):
    client, _, _, _ = setup
    skill = create(client)

    first = publish(client, skill["id"])
    second = publish(client, skill["id"])

    assert first == second


def test_duplicate_public_name(setup):
    client, _, _, other = setup

    data = payload()

    first = create(client, data)
    publish(client, first["id"])

    app.dependency_overrides[get_current_user] = lambda: other

    second = create(client, data)

    response = client.post(
        f"{BASE}/{second['id']}/publish"
    )

    assert response.status_code == 409


def test_add_version(setup):
    client, _, _, _ = setup

    skill = create(client)

    response = client.post(
        f"{BASE}/{skill['id']}/versions",
        json=payload(skill["name"], "2.0"),
    )

    assert response.status_code == 201, response.text
    assert response.json()["version_number"] == 2


def test_duplicate_version(setup):
    client, _, _, _ = setup

    skill = create(client)

    response = client.post(
        f"{BASE}/{skill['id']}/versions",
        json=payload(skill["name"], "1.0"),
    )

    assert response.status_code == 409


def test_version_name_cannot_change(setup):
    client, _, _, _ = setup

    skill = create(client)

    response = client.post(
        f"{BASE}/{skill['id']}/versions",
        json=payload(version="2.0"),
    )

    assert response.status_code == 422


def test_published_version_updates_embedding(setup):
    client, db, _, _ = setup

    skill = create(client)
    publish(client, skill["id"])

    response = client.post(
        f"{BASE}/{skill['id']}/versions",
        json=payload(skill["name"], "2.0"),
    )

    assert response.status_code == 201, response.text

    version = response.json()

    stored = db.execute(
        text("""
            SELECT skill_version_id
            FROM skill_registry_embeddings
            WHERE skill_id = :skill_id
        """),
        {"skill_id": skill["id"]},
    ).scalar_one()

    assert str(stored) == version["id"]


def test_version_retrieval(setup):
    client, _, _, _ = setup

    skill = create(client)

    response = client.get(
        f"{BASE}/{skill['id']}/versions"
    )

    assert response.status_code == 200
    assert len(response.json()) == 1

    version_id = response.json()[0]["id"]

    response = client.get(
        f"{BASE}/{skill['id']}/versions/{version_id}"
    )

    assert response.status_code == 200


def test_fulltext_search(setup):
    client, _, _, _ = setup

    public = create(client)
    private = create(client)

    publish(client, public["id"])

    response = client.get(
        f"{BASE}/search",
        params={"q": "LLM"},
    )

    assert response.status_code == 200, response.text

    ids = {item["id"] for item in response.json()}

    assert public["id"] in ids
    assert private["id"] not in ids


def test_semantic_search(setup):
    client, _, _, _ = setup

    public = create(client)
    private = create(client)

    publish(client, public["id"])

    response = client.get(
        f"{BASE}/semantic-search",
        params={"q": "AI application development"},
    )

    assert response.status_code == 200, response.text

    ids = {item["id"] for item in response.json()}

    assert public["id"] in ids
    assert private["id"] not in ids


@pytest.mark.parametrize(
    "endpoint",
    ["search", "semantic-search"],
)
def test_blank_query(setup, endpoint):
    client, _, _, _ = setup

    response = client.get(
        f"{BASE}/{endpoint}",
        params={"q": "   "},
    )

    assert response.status_code == 422


def test_invalid_spec(setup):
    client, _, _, _ = setup

    response = client.post(BASE, json={"spec": {}})

    assert response.status_code == 422


def test_embedding_failure_prevents_publication(
    setup, monkeypatch
):
    client, _, _, _ = setup

    skill = create(client)

    def unavailable(value):
        raise HTTPException(503, "Embedding unavailable")

    monkeypatch.setattr(
        registry, "embed_text", unavailable
    )

    response = client.post(
        f"{BASE}/{skill['id']}/publish"
    )

    assert response.status_code == 503

    response = client.get(f"{BASE}/{skill['id']}")

    assert response.json()["is_public"] is False
