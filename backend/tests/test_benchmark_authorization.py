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
        "Authorization tests require skillforge_test",
        allow_module_level=True,
    )


engine = create_engine(DATABASE_URL, pool_pre_ping=True)


@pytest.fixture
def security_context(monkeypatch, auth_headers_factory):
    connection = engine.connect()
    transaction = connection.begin()

    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    def override_get_db():
        yield session

    monkeypatch.setitem(
        app.dependency_overrides,
        get_db,
        override_get_db,
    )

    try:
        with TestClient(app) as client:
            yield client, session, auth_headers_factory
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/v1/benchmark/tasks"),
        ("POST", "/api/v1/benchmark/tasks"),
        ("POST", "/api/v1/benchmark/runs"),
        ("GET", "/api/v1/benchmark/runs/{id}"),
        ("GET", "/api/v1/benchmark/runs/{id}/scorecard"),
        ("POST", "/api/v1/benchmark/runs/{id}/scorecard"),
        ("GET", "/api/v1/benchmark/scorecards"),
    ],
)
@pytest.mark.parametrize(
    "identity,expected_status",
    [
        ("anonymous", 401),
        ("invalid", 401),
        ("inactive", 401),
        ("user", 403),
    ],
)
def test_benchmark_access_denied(
    security_context,
    method,
    path,
    identity,
    expected_status,
):
    client, db, create_headers = security_context

    headers = {}

    if identity == "invalid":
        headers = {
            "Authorization": "Bearer invalid-token"
        }
    elif identity == "inactive":
        headers = create_headers(
            db,
            role="admin",
            is_active=False,
        )
    elif identity == "user":
        headers = create_headers(db, role="user")

    response = client.request(
        method,
        path.format(id=uuid4()),
        headers=headers,
        json={} if method == "POST" else None,
    )

    assert response.status_code == expected_status, response.text


def test_admin_can_list_benchmark_tasks(security_context):
    client, db, create_headers = security_context

    response = client.get(
        "/api/v1/benchmark/tasks",
        headers=create_headers(db, role="admin"),
    )

    assert response.status_code == 200, response.text


def test_admin_can_list_scorecards(security_context):
    client, db, create_headers = security_context

    response = client.get(
        "/api/v1/benchmark/scorecards",
        headers=create_headers(db, role="admin"),
    )

    assert response.status_code == 200, response.text
