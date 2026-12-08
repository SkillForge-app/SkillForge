from backend.tests.database_guard import is_safe_test_database

import hashlib
import json
import os
import socket

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

DATABASE_URL = os.environ.get("DATABASE_URL", "")

if not is_safe_test_database(DATABASE_URL):
    pytest.skip(
        "Tests require a dedicated SkillForge test database",
        allow_module_level=True,
    )

from backend.app.db.models import (  # noqa: E402 - Import after database safety guard
    Project,
    SpecVersion,
    Compilation,
    Job,
    Artifact,
)
from backend.app.services.compilation_service import compile_job  # noqa: E402 - Import after database safety guard
from backend.tests.skillspec_fixtures import load_valid_spec  # noqa: E402 - Import after database safety guard


engine = create_engine(DATABASE_URL, pool_pre_ping=True)


@pytest.fixture
def db():
    connection = engine.connect()
    transaction = connection.begin()

    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def create_running_job(db, platform="claude_code"):
    project = Project(name="Compilation Service Test")
    db.add(project)
    db.flush()

    spec_version = SpecVersion(
        project_id=project.id,
        version_number=1,
        spec_data=json.loads(
            json.dumps(load_valid_spec(), default=str)
        ),
    )

    db.add(spec_version)
    db.flush()

    compilation = Compilation(
        project_id=project.id,
        spec_version_id=spec_version.id,
        target_platform=platform,
        status="running",
    )

    db.add(compilation)
    db.flush()

    job = Job(
        safety_conditions=[],
        screening_usage={
            "cost_usd": 0.02,
            "calls": 1,
            "errors": 0,
            "input_tokens": 100,
            "output_tokens": 20,
        },
        compilation_id=compilation.id,
        job_type="compiler_run",
        status="running",
        attempts=1,
    )

    db.add(job)
    db.commit()

    return job.id, compilation.id


def _read_workspace_files(workspace_dir):
    return {
        path.relative_to(workspace_dir): path.read_bytes()
        for path in workspace_dir.rglob("*")
        if path.is_file()
    }


@pytest.mark.parametrize("platform", ["claude_code", "codex"])
def test_compile_job_saves_artifacts_and_workspace(
    db,
    tmp_path,
    monkeypatch,
    platform,
):
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)

    job_id, compilation_id = create_running_job(db, platform)

    # Compilation must not make network connections.
    def fail_network(*args, **kwargs):
        raise AssertionError(
            "Compilation attempted a network connection."
        )

    monkeypatch.setattr(
        socket,
        "create_connection",
        fail_network,
    )

    monkeypatch.setattr(
        socket.socket,
        "connect",
        fail_network,
    )

    compile_job(db, job_id)

    job = db.get(Job, job_id)
    compilation = db.get(Compilation, compilation_id)

    assert job.status == "completed"
    assert compilation.status == "completed"

    artifacts = db.execute(
        select(Artifact).where(
            Artifact.compilation_id == compilation_id
        )
    ).scalars().all()

    expected_files = {
        "claude_code": {
            "CLAUDE.md",
            ".claude/settings.json",
            ".claude/agents/ai-engineer.md",
            ".claude/commands/build-eval-set.md",
            ".claude/commands/design-rag.md",
            ".claude/commands/review-ai-risk.md",
            ".claude/skills/ai-engineer/SKILL.md",
            ".claude/skills/ai-engineer/templates/design-doc.md",
            ".claude/skills/ai-engineer/templates/risk-review.md",
            ".claude/skills/ai-engineer/templates/eval-plan.md",
        },
        "codex": {
            "AGENTS.md",
            ".codex/config.toml",
            ".agents/skills/ai-engineer/SKILL.md",
            ".agents/skills/ai-engineer/templates/design-doc.md",
            ".agents/skills/ai-engineer/templates/risk-review.md",
            ".agents/skills/ai-engineer/templates/eval-plan.md",
        },
    }

    assert {
        artifact.file_path for artifact in artifacts
    } == expected_files[platform]

    # Verify artifact storage and content integrity.
    for artifact in artifacts:
        assert artifact.content_hash
        assert len(artifact.content_hash) == 64
        assert artifact.storage_url

        artifact_path = tmp_path / artifact.storage_url

        assert artifact_path.is_file()

        actual_hash = hashlib.sha256(
            artifact_path.read_bytes()
        ).hexdigest()

        assert artifact.content_hash == actual_hash

    # Verify the workspace contains the same files.
    workspace_dir = (
        tmp_path / "workspaces" / str(compilation_id)
    )

    assert workspace_dir.is_dir()

    first_output = _read_workspace_files(workspace_dir)

    assert {
        path.as_posix() for path in first_output
    } == expected_files[platform]

    artifact_output = {
        artifact.file_path: (
            tmp_path / artifact.storage_url
        ).read_bytes()
        for artifact in artifacts
    }

    workspace_output = {
        path.as_posix(): content
        for path, content in first_output.items()
    }

    assert artifact_output == workspace_output

    # Verify the generated native skill is stored.
    skill_paths = {
        "claude_code": (
            ".claude/skills/ai-engineer/SKILL.md"
        ),
        "codex": (
            ".agents/skills/ai-engineer/SKILL.md"
        ),
    }

    skill_path = skill_paths[platform]

    assert skill_path in workspace_output

    skill_content = workspace_output[
        skill_path
    ].decode("utf-8")

    assert skill_content.startswith("---\n")
    assert "name: ai-engineer" in skill_content
    assert "description:" in skill_content
    assert "# AI Engineer" in skill_content

    # Simulate an old artifact record.
    old_artifact = artifacts[0]
    old_artifact.file_path = "stale-file.txt"

    # Add a stale workspace file.
    stale_file = workspace_dir / "stale-file.txt"

    stale_file.write_text(
        "stale",
        encoding="utf-8",
    )

    db.commit()

    # Run the same compilation again.
    job.status = "running"
    compilation.status = "running"

    db.commit()

    compile_job(db, job_id)

    second_output = _read_workspace_files(
        workspace_dir
    )

    # Same spec must produce byte-identical output.
    assert first_output == second_output

    # Old files must not remain.
    assert not stale_file.exists()

    # Old artifact records must be removed.
    updated_artifacts = db.execute(
        select(Artifact).where(
            Artifact.compilation_id == compilation_id
        )
    ).scalars().all()

    assert {
        artifact.file_path
        for artifact in updated_artifacts
    } == expected_files[platform]

    assert all(
        artifact.file_path != "stale-file.txt"
        for artifact in updated_artifacts
    )

    assert db.get(Job, job_id).status == "completed"

    assert (
        db.get(Compilation, compilation_id).status
        == "completed"
    )


def test_compile_job_marks_unsupported_platform_failed(
    db,
    tmp_path,
    monkeypatch,
):
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)

    job_id, compilation_id = create_running_job(
        db,
        platform="unsupported",
    )

    compile_job(db, job_id)

    job = db.get(Job, job_id)
    compilation = db.get(Compilation, compilation_id)

    assert job.status == "failed"
    assert compilation.status == "failed"

    assert (
        job.error_message == "Compilation execution failed unexpectedly."
    )

    artifacts = db.execute(
        select(Artifact).where(
            Artifact.compilation_id == compilation_id
        )
    ).scalars().all()

    assert artifacts == []

    workspace_dir = (
        tmp_path / "workspaces" / str(compilation_id)
    )

    assert not workspace_dir.exists()


@pytest.mark.parametrize("recover", [True, False])
def test_compilation_retry_lifecycle(
    db,
    tmp_path,
    monkeypatch,
    recover,
):
    from datetime import datetime, timedelta, timezone

    from backend.app.core.config import settings
    from backend.app.services.compilation_service import COMPILERS
    from backend.app.services.job_service import claim_next_job

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(settings, "JOB_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(settings, "JOB_RETRY_DELAY_SECONDS", 10)
    monkeypatch.setattr(settings, "JOB_RETRY_MAX_DELAY_SECONDS", 30)

    job_id, compilation_id = create_running_job(db)

    original_compiler = COMPILERS["claude_code"]

    class TemporaryFailureCompiler:
        def compile(self, *args, **kwargs):
            raise TimeoutError("Temporary compilation failure")

    monkeypatch.setitem(
        COMPILERS,
        "claude_code",
        TemporaryFailureCompiler,
    )

    compile_job(db, job_id)

    job = db.get(Job, job_id)
    compilation = db.get(Compilation, compilation_id)

    assert job.status == "queued", (
        f"Job status: {job.status}, "
        f"Error: {job.error_message}, "
        f"Attempts: {job.attempts}, "
        f"Compilation status: {compilation.status}"
    )
    assert job.attempts == 1
    assert job.next_attempt_at is not None
    assert job.completed_at is None
    assert compilation.status == "pending"
    assert job.error_message == "Compilation execution exceeded its time limit."

    # The retry must not run before its scheduled time.
    assert claim_next_job(db) is None

    # Simulate the retry delay passing.
    job.next_attempt_at = (
        datetime.now(timezone.utc) - timedelta(seconds=1)
    )
    db.commit()

    claimed = claim_next_job(db)

    assert claimed is not None
    assert claimed.id == job_id
    assert claimed.attempts == 2

    if recover:
        monkeypatch.setitem(
            COMPILERS,
            "claude_code",
            original_compiler,
        )

        compile_job(db, job_id)

        assert job.status == "completed"
        assert compilation.status == "completed"
        assert job.next_attempt_at is None
        assert job.error_message is None

    else:
        compile_job(db, job_id)

        assert job.status == "queued"
        assert job.attempts == 2
        assert job.next_attempt_at is not None

        job.next_attempt_at = (
            datetime.now(timezone.utc) - timedelta(seconds=1)
        )
        db.commit()

        claimed = claim_next_job(db)

        assert claimed is not None
        assert claimed.attempts == 3

        compile_job(db, job_id)

        assert job.status == "failed"
        assert compilation.status == "failed"
        assert job.attempts == 3
        assert job.next_attempt_at is None
        assert job.completed_at is not None
        assert job.error_message == "Compilation execution exceeded its time limit."
        assert claim_next_job(db) is None


@pytest.mark.parametrize(
    "platform", ["claude_code", "codex", "chatgpt", "generic"]
)
def test_compile_job_persists_package(
    db, tmp_path, monkeypatch, platform
):
    import hashlib
    import io
    import zipfile
    from unittest.mock import Mock

    from sqlalchemy import select

    from backend.app.db.models import CompilationPackage
    from backend.app.services.compilation_service import compile_job
    from backend.app.services.package_storage import PackageStorage
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(settings, "PACKAGE_STORAGE_ENABLED", True)

    storage = Mock()

    monkeypatch.setattr(
        PackageStorage,
        "from_env",
        lambda: storage,
    )

    job_id, compilation_id = create_running_job(db, platform)

    compile_job(db, job_id)

    job = db.get(Job, job_id)

    assert job is not None
    assert job.status == "completed", job.error_message

    record = db.scalar(
        select(CompilationPackage).where(
            CompilationPackage.compilation_id == compilation_id
        )
    )

    assert record is not None
    assert record.size_bytes > 0
    assert record.file_count > 0

    storage.upload.assert_called_once()

    key, uploaded = storage.upload.call_args.args

    assert key == record.object_key
    assert record.checksum == uploaded.checksum
    assert record.checksum == hashlib.sha256(
        uploaded.data
    ).hexdigest()

    assert record.size_bytes == len(uploaded.data)

    with zipfile.ZipFile(io.BytesIO(uploaded.data)) as archive:
        assert archive.testzip() is None
        assert len(archive.namelist()) == record.file_count


@pytest.mark.parametrize(
    "failure,attempts,expected_status",
    [
        ("connection", 1, "queued"),
        ("timeout", 1, "queued"),
        ("503", 1, "queued"),
        ("429", 1, "queued"),
        ("403", 1, "failed"),
        ("503", 3, "failed"),
    ],
)
def test_package_storage_failure_retry(
    db, tmp_path, monkeypatch, failure, attempts, expected_status
):
    from unittest.mock import Mock

    from botocore.exceptions import (
        ClientError,
        EndpointConnectionError,
        ReadTimeoutError,
    )

    from backend.app.core.config import settings
    from backend.app.db.models import CompilationPackage
    from backend.app.services.package_storage import PackageStorage

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(settings, "JOB_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(settings, "JOB_RETRY_DELAY_SECONDS", 10)
    monkeypatch.setattr(settings, "JOB_RETRY_MAX_DELAY_SECONDS", 30)
    monkeypatch.setattr(settings, "PACKAGE_STORAGE_ENABLED", True)

    endpoint = "http://storage.invalid"

    if failure == "connection":
        error = EndpointConnectionError(endpoint_url=endpoint)
    elif failure == "timeout":
        error = ReadTimeoutError(endpoint_url=endpoint)
    else:
        codes = {
            "503": "ServiceUnavailable",
            "429": "Throttling",
            "403": "AccessDenied",
        }

        error = ClientError(
            {
                "Error": {
                    "Code": codes[failure],
                    "Message": "Sensitive storage error",
                },
                "ResponseMetadata": {
                    "HTTPStatusCode": int(failure),
                },
            },
            "PutObject",
        )

    storage = Mock()
    storage.upload.side_effect = error

    monkeypatch.setattr(
        PackageStorage,
        "from_env",
        lambda: storage,
    )

    job_id, compilation_id = create_running_job(db)

    job = db.get(Job, job_id)
    job.attempts = attempts
    db.commit()

    compile_job(db, job_id)

    job = db.get(Job, job_id)
    compilation = db.get(Compilation, compilation_id)

    storage.upload.assert_called_once()

    assert job.status == expected_status
    assert job.attempts == attempts
    assert job.error_message
    assert "Sensitive storage error" not in job.error_message
    assert endpoint not in job.error_message

    if expected_status == "queued":
        assert compilation.status == "pending"
        assert job.next_attempt_at is not None
        assert job.completed_at is None
    else:
        assert compilation.status == "failed"
        assert job.next_attempt_at is None
        assert job.completed_at is not None

    assert db.scalar(
        select(CompilationPackage).where(
            CompilationPackage.compilation_id == compilation_id
        )
    ) is None

    assert db.execute(
        select(Artifact).where(
            Artifact.compilation_id == compilation_id
        )
    ).scalars().all() == []

    assert not (tmp_path / str(compilation_id)).exists()
    assert not (
        tmp_path / "workspaces" / str(compilation_id)
    ).exists()


def test_be14_compile_rejects_takedown_after_enqueue(
    db, tmp_path, monkeypatch
):
    from unittest.mock import Mock

    from backend.app.core.config import settings
    from backend.app.services.compilation_service import COMPILERS
    from backend.app.services.moderation_blocklist import block_spec

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)

    job_id, compilation_id = create_running_job(db)

    compilation = db.get(Compilation, compilation_id)
    spec = db.get(SpecVersion, compilation.spec_version_id)

    from uuid import uuid4

    block_spec(db, uuid4(), spec.spec_data)
    db.commit()

    compiler = Mock()

    monkeypatch.setitem(
        COMPILERS,
        "claude_code",
        compiler,
    )

    compile_job(db, job_id)

    assert db.get(Job, job_id).status == "failed"
    assert db.get(Compilation, compilation_id).status == "failed"

    compiler.assert_not_called()

    assert db.execute(
        select(Artifact).where(
            Artifact.compilation_id == compilation_id
        )
    ).scalars().all() == []

    assert not (tmp_path / str(compilation_id)).exists()


@pytest.mark.parametrize(
    "conditions,usage",
    [
        (None, {"cost_usd": 0.02}),
        ([], None),
        (["unknown_condition"], {"cost_usd": 0.02}),
    ],
)
def test_be14_compile_rejects_invalid_clearance(
    db, tmp_path, monkeypatch, conditions, usage
):
    from unittest.mock import Mock

    from backend.app.core.config import settings
    from backend.app.services.compilation_service import COMPILERS

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)

    job_id, compilation_id = create_running_job(db)

    job = db.get(Job, job_id)
    job.safety_conditions = conditions
    job.screening_usage = usage
    db.commit()

    compiler = Mock()

    monkeypatch.setitem(
        COMPILERS,
        "claude_code",
        compiler,
    )

    compile_job(db, job_id)

    assert db.get(Job, job_id).status == "failed"
    assert db.get(Compilation, compilation_id).status == "failed"

    compiler.assert_not_called()

    assert not (tmp_path / str(compilation_id)).exists()


def test_be14_compile_preserves_allowed_conditions(
    db, tmp_path, monkeypatch
):
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(settings, "PACKAGE_STORAGE_ENABLED", False)

    job_id, compilation_id = create_running_job(db)

    job = db.get(Job, job_id)
    job.safety_conditions = ["privacy_protection"]
    db.commit()

    compile_job(db, job_id)

    db.expire_all()

    job = db.get(Job, job_id)

    assert job.status == "completed"
    assert job.safety_conditions == ["privacy_protection"]

    assert db.get(Compilation, compilation_id).status == "completed"

    assert (
        tmp_path / "workspaces" / str(compilation_id) / "CLAUDE.md"
    ).is_file()
