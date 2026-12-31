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

DATABASE_URL = os.environ.get("DATABASE_URL", "")

if not is_safe_test_database(DATABASE_URL):
    pytest.skip(
        "Tests require DATABASE_URL pointing to skillforge_test",
        allow_module_level=True,
    )

from backend.app.main import app  # noqa: E402 - Import after database safety guard
from backend.app.db.session import get_db  # noqa: E402 - Import after database safety guard


engine = create_engine(DATABASE_URL, pool_pre_ping=True)


@pytest.fixture
def client(auth_headers_factory, monkeypatch):
    from backend.app.api.routes import runs

    monkeypatch.setattr(
        runs,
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


def load_valid_spec():
    path = Path(__file__).parent / "fixtures" / "skillspec.yaml"
    return json.loads(
        json.dumps(
            yaml.safe_load(path.read_text(encoding="utf-8-sig")),
            default=str,
        )
    )


def create_run(client):
    project = client.post(
        "/api/v1/projects",
        json={
            "name": f"Runs API Test {uuid4()}",
            "description": "Testing compiler runs",
        },
    )
    assert project.status_code == 201
    project_id = project.json()["id"]

    version = client.post(
        f"/api/v1/projects/{project_id}/versions",
        json={"spec": load_valid_spec()},
    )
    assert version.status_code == 201

    response = client.post(
        "/api/v1/runs",
        json={
            "project_id": project_id,
            "spec_version_id": version.json()["id"],
            "target_platform": "claude_code",
        },
    )
    assert response.status_code == 201
    return response.json()


def test_create_and_get_run(client):
    run = create_run(client)

    assert run["status"] == "pending"
    assert run["target_platform"] == "claude_code"

    response = client.get(f"/api/v1/runs/{run['id']}")

    assert response.status_code == 200
    assert response.json()["id"] == run["id"]
    assert response.json()["status"] == "pending"


def test_create_run_with_missing_project_returns_404(client):
    response = client.post(
        "/api/v1/runs",
        json={
            "project_id": str(uuid4()),
            "spec_version_id": str(uuid4()),
            "target_platform": "claude_code",
        },
    )

    assert response.status_code == 404


def test_get_missing_run_returns_404(client):
    response = client.get(f"/api/v1/runs/{uuid4()}")

    assert response.status_code == 404


def test_submit_run_result_and_reject_duplicate(client):
    run = create_run(client)

    result = client.post(
        f"/api/v1/runs/{run['id']}/result",
        json={
            "status": "completed",
            "artifacts": {
                "CLAUDE.md": "generated/CLAUDE.md",
            },
        },
    )

    assert result.status_code == 200
    assert result.json()["status"] == "completed"

    duplicate = client.post(
        f"/api/v1/runs/{run['id']}/result",
        json={"status": "completed"},
    )

    assert duplicate.status_code == 409


def test_download_is_refused_until_the_run_is_completed(client):
    run = create_run(client)

    response = client.get(f"/api/v1/runs/{run['id']}/download")

    assert response.status_code == 409


def test_download_of_an_unknown_run_is_404(client):
    assert client.get(f"/api/v1/runs/{uuid4()}/download").status_code == 404


def test_download_returns_the_compiled_files_as_a_zip(client, tmp_path, monkeypatch):
    import hashlib
    import io
    import zipfile

    from backend.app.core.config import settings
    from backend.app.services.compilation_service import compile_job
    from backend.app.services.job_service import claim_next_job
    from backend.app.db.session import get_db as real_get_db

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)
    run = create_run(client)

    db = next(app.dependency_overrides[real_get_db]())
    job = claim_next_job(db)
    compile_job(db, job.id)

    response = client.get(f"/api/v1/runs/{run['id']}/download")

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"].endswith('.zip"')
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
        assert names, "the zip has no files"
        for name in names:
            on_disk = (tmp_path / run["id"] / name).read_bytes()
            assert archive.read(name) == on_disk
            assert hashlib.sha256(on_disk).hexdigest()
@pytest.mark.parametrize(
    "job_status,compilation_status",
    [
        ("running", "running"),
        ("queued", "pending"),
    ],
)
def test_worker_managed_run_rejects_external_result(
    client,
    job_status,
    compilation_status,
):
    from uuid import UUID

    from backend.app.db.models import Compilation, Job, Artifact

    run = create_run(client)
    run_id = UUID(run["id"])

    db = next(app.dependency_overrides[get_db]())

    compilation = db.get(Compilation, run_id)

    job = (
        db.query(Job)
        .filter(Job.compilation_id == run_id)
        .one()
    )

    compilation.status = compilation_status

    job.status = job_status
    job.attempts = 1

    db.commit()

    response = client.post(
        f"/api/v1/runs/{run_id}/result",
        json={
            "status": "completed",
            "artifacts": {
                "CLAUDE.md": "unexpected/CLAUDE.md",
            },
        },
    )

    assert response.status_code == 409

    assert response.json()["detail"] == (
        "Run is managed by the background worker"
    )

    db.expire_all()

    assert job.status == job_status
    assert job.attempts == 1
    assert compilation.status == compilation_status

    assert (
        db.query(Artifact)
        .filter(Artifact.compilation_id == run_id)
        .count()
        == 0
    )

def test_compilation_cross_user_authorization(
    client,
    auth_headers_factory,
):
    db = next(app.dependency_overrides[get_db]())

    owner_headers = auth_headers_factory(db, role="user")
    other_headers = auth_headers_factory(db, role="user")
    admin_headers = auth_headers_factory(db, role="admin")

    client.headers.update(owner_headers)

    run = create_run(client)
    run_id = run["id"]

    for method, suffix in (
        ("GET", ""),
        ("GET", "/download"),
        ("POST", "/download-link"),
    ):
        response = client.request(
            method,
            f"/api/v1/runs/{run_id}{suffix}",
            headers=other_headers,
        )

        assert response.status_code == 404, response.text

    response = client.post(
        f"/api/v1/runs/{run_id}/result",
        headers=owner_headers,
        json={"status": "completed"},
    )

    assert response.status_code == 403, response.text

    response = client.get(
        f"/api/v1/runs/{run_id}",
        headers=owner_headers,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "pending"

    response = client.get(
        f"/api/v1/runs/{run_id}",
        headers=admin_headers,
    )

    assert response.status_code == 200

    client.headers.pop("Authorization", None)

    response = client.get(f"/api/v1/runs/{run_id}")

    assert response.status_code == 401


@pytest.mark.parametrize("status_code", [422, 429, 503])
def test_be14_rejected_compile_creates_no_job(
    client, monkeypatch, status_code,
):
    from fastapi import HTTPException
    from unittest.mock import Mock

    from backend.app.api.routes import runs
    from backend.app.db.models import Compilation, Job

    project = client.post(
        "/api/v1/projects",
        json={"name": f"BE14 Safety {uuid4()}"},
    )

    assert project.status_code == 201, project.text

    project_id = project.json()["id"]

    version = client.post(
        f"/api/v1/projects/{project_id}/versions",
        json={"spec": load_valid_spec()},
    )

    assert version.status_code == 201, version.text

    db = next(app.dependency_overrides[get_db]())

    compilations_before = db.query(Compilation).count()
    jobs_before = db.query(Job).count()

    screen = Mock(side_effect=HTTPException(
        status_code=status_code,
        detail="Safety screening rejected.",
    ))

    monkeypatch.setattr(
        runs,
        "ensure_manual_spec_safe",
        screen,
    )

    response = client.post(
        "/api/v1/runs",
        json={
            "project_id": project_id,
            "spec_version_id": version.json()["id"],
            "target_platform": "claude_code",
        },
    )

    assert response.status_code == status_code, response.text

    screen.assert_called_once()

    db.expire_all()

    assert db.query(Compilation).count() == compilations_before
    assert db.query(Job).count() == jobs_before


def test_be10_preview_owner_and_archive_parity(
    client, tmp_path, monkeypatch, auth_headers_factory,
):
    import hashlib
    import io
    import zipfile

    from backend.app.core.config import settings
    from backend.app.services.compilation_service import compile_job
    from backend.app.services.job_service import claim_next_job

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(settings, "PACKAGE_STORAGE_ENABLED", False)

    db = next(app.dependency_overrides[get_db]())
    owner = auth_headers_factory(db, role="user")
    other = auth_headers_factory(db, role="user")

    client.headers.update(owner)
    run = create_run(client)
    base = f"/api/v1/runs/{run['id']}"

    for endpoint in ("files", "installation"):
        assert client.get(f"{base}/{endpoint}").status_code == 409
        assert client.get(
            f"{base}/{endpoint}", headers=other
        ).status_code == 404

    job = claim_next_job(db)
    assert job is not None
    compile_job(db, job.id)

    download = client.get(f"{base}/download")
    preview = client.get(f"{base}/files")
    install = client.get(f"{base}/installation")

    assert download.status_code == 200, download.text
    assert preview.status_code == 200, preview.text
    assert install.status_code == 200, install.text

    assert preview.headers["Cache-Control"] == "no-store"
    assert install.headers["Cache-Control"] == "no-store"

    payload = preview.json()

    assert payload["checksum"] == hashlib.sha256(
        download.content
    ).hexdigest()

    with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
        assert payload["file_count"] == len(archive.namelist())
        assert {f["path"] for f in payload["files"]} == set(
            archive.namelist()
        )

        for entry in payload["files"]:
            data = archive.read(entry["path"])
            assert entry["content"].encode("utf-8") == data
            assert entry["size_bytes"] == len(data)
            assert entry["checksum"] == hashlib.sha256(data).hexdigest()

    assert install.json()["destination_path"].startswith(
        ".claude/skills/"
    )

    for endpoint in ("files", "installation"):
        assert client.get(
            f"{base}/{endpoint}", headers=other
        ).status_code == 404


@pytest.mark.parametrize(
    "guard",
    ["ensure_spec_not_blocked", "ensure_package_not_blocked"],
)
def test_be10_preview_respects_moderation(
    client, tmp_path, monkeypatch, guard,
):
    from unittest.mock import Mock

    from fastapi import HTTPException

    from backend.app.api.routes import runs
    from backend.app.core.config import settings
    from backend.app.services.compilation_service import compile_job
    from backend.app.services.job_service import claim_next_job

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(settings, "PACKAGE_STORAGE_ENABLED", False)

    run = create_run(client)
    db = next(app.dependency_overrides[get_db]())
    job = claim_next_job(db)
    assert job is not None
    compile_job(db, job.id)

    blocked = Mock(
        side_effect=HTTPException(
            status_code=409,
            detail="Package blocked by moderation",
        )
    )
    monkeypatch.setattr(runs, guard, blocked)

    for endpoint in ("files", "installation"):
        response = client.get(
            f"/api/v1/runs/{run['id']}/{endpoint}"
        )
        assert response.status_code == 409, response.text

    assert blocked.call_count == 2


def test_p0_1_spec_rejection_on_compile_is_machine_readable(
    client, monkeypatch,
):
    from fastapi import HTTPException

    from backend.app.api.routes import runs
    from backend.app.pipeline.safety_adapter import ScreeningRejected

    project = client.post(
        "/api/v1/projects",
        json={"name": f"P0-1 Spec Safety {uuid4()}"},
    )
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]

    version = client.post(
        f"/api/v1/projects/{project_id}/versions",
        json={"spec": load_valid_spec()},
    )
    assert version.status_code == 201, version.text

    def reject(spec):
        raise ScreeningRejected(
            HTTPException(
                422,
                detail={
                    "code": "blocked.fraud_scams",
                    "message": "Request blocked.",
                },
            ),
            {"calls": 1, "cost_usd": 0.01},
            error_code="spec_rejected",
            category="fraud_scams",
        )

    monkeypatch.setattr(runs, "ensure_manual_spec_safe", reject)

    response = client.post(
        "/api/v1/runs",
        json={
            "project_id": project_id,
            "spec_version_id": version.json()["id"],
            "target_platform": "claude_code",
        },
    )

    assert response.status_code == 422
    assert response.json() == {
        "detail": {
            "code": "blocked.fraud_scams",
            "message": "Request blocked.",
        },
        "error_code": "spec_rejected",
        "category": "fraud_scams",
    }
