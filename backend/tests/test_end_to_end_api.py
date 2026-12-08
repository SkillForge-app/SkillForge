from backend.tests.database_guard import is_safe_test_database

import json
import os
import subprocess
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

DATABASE_URL = os.environ.get("DATABASE_URL", "")

if not is_safe_test_database(DATABASE_URL):
    pytest.skip(
        "End-to-end tests require DATABASE_URL pointing to skillforge_test",
        allow_module_level=True,
    )

from backend.app.main import app  # noqa: E402 - Import after database safety guard
from backend.app.db.session import get_db  # noqa: E402 - Import after database safety guard
from backend.app.db.models import Artifact, Job  # noqa: E402 - Import after database safety guard
from backend.app.services.compilation_service import compile_job  # noqa: E402 - Import after database safety guard


engine = create_engine(DATABASE_URL, pool_pre_ping=True)


@pytest.fixture
def client_and_db(auth_headers_factory):
    connection = engine.connect()
    transaction = connection.begin()

    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as test_client:
            test_client.headers.update(
                auth_headers_factory(session, role="user")
            )
            yield test_client, session, connection

    finally:
        app.dependency_overrides.pop(get_db, None)
        session.close()
        transaction.rollback()
        connection.close()


def load_valid_spec():
    path = Path(__file__).parent / "fixtures" / "skillspec.yaml"

    return json.loads(
        json.dumps(
            yaml.safe_load(
                path.read_text(encoding="utf-8-sig")
            ),
            default=str,
        )
    )


@pytest.mark.parametrize(
    "platform,instruction_file",
    [
        ("claude_code", "CLAUDE.md"),
        ("codex", "AGENTS.md"),
        ("chatgpt", "INSTRUCTIONS.md"),
        ("generic", "SKILL.md"),
    ],
)
def test_design_spec_compile_end_to_end(
    client_and_db,
    monkeypatch,
    tmp_path,
    platform,
    instruction_file,
):
    client, session, connection = client_and_db
    spec = load_valid_spec()

    # 1. Create a project through the API.
    project_response = client.post(
        "/api/v1/projects",
        json={
            "name": f"End-to-End Test {uuid4()}",
            "description": (
                "Design to SkillSpec to compiler integration test"
            ),
        },
    )

    assert project_response.status_code == 201, project_response.text

    project_id = project_response.json()["id"]

    # 2. Validate the SkillSpec.
    validation_response = client.post(
        "/api/v1/specs/validate",
        json={"spec": spec},
    )

    assert validation_response.status_code == 200
    assert validation_response.json()["valid"] is True
    assert validation_response.json()["errors"] == []

    # 3. Save the validated SkillSpec.
    version_response = client.post(
        f"/api/v1/projects/{project_id}/versions",
        json={"spec": spec},
    )

    assert version_response.status_code == 201, version_response.text

    version = version_response.json()

    assert version["version_number"] == 1

    from backend.app.api.routes import runs

    monkeypatch.setattr(
        runs,
        "ensure_manual_spec_safe",
        lambda spec: {
            "conditions": [],
            "usage": {
                "cost_usd": 0.02,
                "calls": 1,
                "errors": 0,
                "input_tokens": 100,
                "output_tokens": 20,
            },
        },
    )

    # 4. Request a Claude Code compilation.
    run_response = client.post(
        "/api/v1/runs",
        json={
            "project_id": project_id,
            "spec_version_id": version["id"],
            "target_platform": platform,
        },
    )

    assert run_response.status_code == 201, run_response.text

    run = run_response.json()
    run_id = run["id"]

    assert run["status"] == "pending"
    assert run["target_platform"] == platform

    # 5. Execute the worker inside the isolated test transaction.
    from backend.app import worker
    from backend.app.core.config import settings

    monkeypatch.setattr(
        settings,
        "ARTIFACTS_DIR",
        tmp_path,
    )

    def test_session_factory():
        return Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
        )

    monkeypatch.setattr(
        worker,
        "SessionLocal",
        test_session_factory,
    )

    executor_calls = []

    def test_subprocess_run(
        command,
        *,
        timeout,
        check,
        env,
    ):
        assert "SKILLFORGE_JOB_TRACE_CONTEXT" in env
        assert command[1:3] == [
            "-m",
            "backend.app.compilation_executor",
        ]

        assert timeout == settings.JOB_TIMEOUT_SECONDS
        assert check is True

        job_id = UUID(command[-2])
        assert int(command[-1]) == 1

        executor_calls.append(job_id)

        executor_db = test_session_factory()

        try:
            compile_job(executor_db, job_id)

        finally:
            executor_db.close()

        return subprocess.CompletedProcess(
            args=command,
            returncode=0,
        )

    monkeypatch.setattr(
        worker.subprocess,
        "run",
        test_subprocess_run,
    )

    assert worker.process_one_job() is True
    assert len(executor_calls) == 1

    # Refresh database state after worker execution.
    session.expire_all()

    # 6. Verify the completed run.
    completed_response = client.get(
        f"/api/v1/runs/{run_id}"
    )

    assert completed_response.status_code == 200

    assert (
        completed_response.json()["status"]
        == "completed"
    )

    # 7. Verify successful job completion.
    job = session.query(Job).filter_by(
        compilation_id=run_id,
    ).one()

    assert job.id == executor_calls[0]
    assert job.status == "completed"
    assert job.safety_conditions == []
    assert job.screening_usage["cost_usd"] == 0.02
    assert job.attempts == 1
    assert job.error_message is None
    assert job.next_attempt_at is None
    assert job.completed_at is not None

    # 8. Verify artifact records.
    artifacts = session.query(Artifact).filter_by(
        compilation_id=run_id,
    ).all()

    assert artifacts

    assert any(
        artifact.file_path == instruction_file
        for artifact in artifacts
    )

    assert all(
        artifact.content_hash
        for artifact in artifacts
    )

    # 9. Verify generated files.
    generated_files = list(
        tmp_path.rglob(instruction_file)
    )

    assert generated_files
    assert generated_files[0].is_file()

    assert generated_files[0].read_text(
        encoding="utf-8"
    ).strip()

    # 10. Verify the owner can download a valid package.
    import io
    import zipfile

    from backend.app.compiler.package_validator import validate_package

    download = client.get(f"/api/v1/runs/{run_id}/download")
    assert download.status_code == 200, download.text

    with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
        assert archive.testzip() is None
        files = {
            name: archive.read(name).decode("utf-8")
            for name in archive.namelist()
        }

    assert instruction_file in files
    validate_package(files, platform)

    if platform in {"chatgpt", "generic"}:
        assert set(files) == {instruction_file, "manifest.json"}
        manifest = json.loads(files["manifest.json"])
        assert manifest["platform"] == platform
        assert manifest["instruction_file"] == instruction_file
