from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response

from backend.app.api.routes.runs import create_package_download_link
from backend.app.services.package_service import persist_package
from backend.app.services.package_storage import PackageStorage


def test_persist_package():
    db = Mock()
    db.scalar.return_value = None
    storage = Mock()

    compilation_id = uuid4()
    project_id = uuid4()

    record = persist_package(
        db,
        compilation_id,
        project_id,
        {"AGENTS.md": b"Instructions"},
        storage,
    )

    assert record.compilation_id == compilation_id
    assert len(record.checksum) == 64
    assert record.size_bytes > 0
    assert record.file_count == 1

    storage.upload.assert_called_once()
    db.add.assert_called_once_with(record)
    db.flush.assert_called_once()


def test_existing_package_is_reused():
    db = Mock()
    storage = Mock()

    compilation_id = uuid4()
    project_id = uuid4()
    files = {"AGENTS.md": b"Instructions"}

    db.scalar.return_value = None

    first = persist_package(
        db, compilation_id, project_id, files, storage
    )

    db.scalar.return_value = first

    second = persist_package(
        db, compilation_id, project_id, files, storage
    )

    assert first is second
    storage.upload.assert_called_once()


def test_different_package_rejected():
    db = Mock()
    storage = Mock()

    existing = Mock()
    existing.checksum = "a" * 64
    db.scalar.return_value = existing

    with pytest.raises(ValueError):
        persist_package(
            db,
            uuid4(),
            uuid4(),
            {"AGENTS.md": b"Different content"},
            storage,
        )

    storage.upload.assert_not_called()


def test_failed_upload_does_not_create_record():
    db = Mock()
    db.scalar.return_value = None

    storage = Mock()
    storage.upload.side_effect = ConnectionError("Unavailable")

    with pytest.raises(ConnectionError):
        persist_package(
            db,
            uuid4(),
            uuid4(),
            {"AGENTS.md": b"Instructions"},
            storage,
        )

    db.add.assert_not_called()
    db.flush.assert_not_called()


def test_download_link(monkeypatch):
    db = Mock()
    db.get.return_value.status = "completed"
    db.get.return_value.spec_data = {
        "skill": {
            "name": "test-skill",
            "version": "1.0",
        }
    }
    db.execute.return_value.scalar_one.return_value = False


    package = Mock()
    package.id = uuid4()
    package.object_key = "example/1/package.zip"
    package.checksum = "a" * 64
    package.size_bytes = 100
    package.file_count = 2

    db.scalar.return_value = package

    storage = Mock()
    storage.download_url.return_value = (
        "https://storage.example.com/package.zip?signature=test"
    )

    monkeypatch.setattr(
        PackageStorage,
        "from_env",
        lambda: storage,
    )

    run_id = uuid4()
    response = Response()

    result = create_package_download_link(
        run_id, response, db, Mock(role="admin")
    )

    assert result.compilation_id == run_id
    assert result.package_id == package.id
    assert result.checksum == package.checksum
    assert result.expires_in == 900
    assert result.expires_at > datetime.now(timezone.utc)
    assert response.headers["Cache-Control"] == "no-store"

    storage.download_url.assert_called_once_with(
        package.object_key
    )


def test_missing_run():
    db = Mock()
    db.get.return_value = None

    with pytest.raises(HTTPException) as error:
        create_package_download_link(uuid4(), Response(), db, Mock(role="admin"))

    assert error.value.status_code == 404


def test_incomplete_run():
    db = Mock()
    db.get.return_value.status = "running"

    with pytest.raises(HTTPException) as error:
        create_package_download_link(uuid4(), Response(), db, Mock(role="admin"))

    assert error.value.status_code == 409


def test_missing_package():
    db = Mock()
    db.get.return_value.status = "completed"
    db.get.return_value.spec_data = {
        "skill": {
            "name": "test-skill",
            "version": "1.0",
        }
    }
    db.execute.return_value.scalar_one.return_value = False

    db.scalar.return_value = None

    with pytest.raises(HTTPException) as error:
        create_package_download_link(uuid4(), Response(), db, Mock(role="admin"))

    assert error.value.status_code == 404


def test_storage_unavailable(monkeypatch):
    db = Mock()
    db.get.return_value.status = "completed"
    db.get.return_value.spec_data = {
        "skill": {
            "name": "test-skill",
            "version": "1.0",
        }
    }
    db.execute.return_value.scalar_one.return_value = False


    def unavailable():
        raise RuntimeError("Storage unavailable")

    monkeypatch.setattr(
        PackageStorage,
        "from_env",
        unavailable,
    )

    with pytest.raises(HTTPException) as error:
        create_package_download_link(uuid4(), Response(), db, Mock(role="admin"))

    assert error.value.status_code == 503


def test_download_link_http(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.app.main import app
    from backend.app.api.routes.runs import get_db
    from backend.app.core.auth_dependencies import get_current_user

    run_id = uuid4()
    db = Mock()
    db.get.return_value.status = "completed"
    db.get.return_value.spec_data = {
        "skill": {
            "name": "test-skill",
            "version": "1.0",
        }
    }
    db.execute.return_value.scalar_one.return_value = False


    package = Mock()
    package.id = uuid4()
    package.object_key = "example/1/package.zip"
    package.checksum = "a" * 64
    package.size_bytes = 100
    package.file_count = 2

    db.scalar.return_value = package

    storage = Mock()
    storage.download_url.return_value = (
        "https://storage.example.com/package.zip?signature=test"
    )

    monkeypatch.setattr(
        PackageStorage,
        "from_env",
        lambda: storage,
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_db,
        lambda: db,
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: Mock(role="admin"),
    )

    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/runs/{run_id}/download-link"
        )

    assert response.status_code == 200

    data = response.json()

    assert data["package_id"] == str(package.id)
    assert data["compilation_id"] == str(run_id)
    assert data["checksum"] == package.checksum
    assert data["expires_in"] == 900
    assert data["download_url"] == storage.download_url.return_value
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [(None, 401), ("user", 404)],
)
def test_download_link_access_denied(
    monkeypatch, role, expected_status
):
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.core.auth_dependencies import get_current_user
    from backend.app.api.routes.runs import get_db

    db = Mock()

    monkeypatch.setitem(
        app.dependency_overrides,
        get_db,
        lambda: db,
    )

    if role is not None:
        monkeypatch.setitem(
            app.dependency_overrides,
            get_current_user,
            lambda: Mock(role=role),
        )

    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/runs/{uuid4()}/download-link"
        )

    assert response.status_code == expected_status
    if role is None:
        db.get.assert_not_called()
    else:
        db.get.assert_called()
        db.scalar.assert_not_called()
