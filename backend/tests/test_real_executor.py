from backend.tests.database_guard import is_safe_test_database

import json
import os
import subprocess
import sys
import hashlib
from pathlib import Path
from uuid import uuid4

from backend.app.core.trace_context import capture_trace_context
from backend.app.core.tracing import get_tracer

import pytest
import yaml
from sqlalchemy import delete, select


DATABASE_URL = os.environ.get("DATABASE_URL", "")

if not is_safe_test_database(DATABASE_URL):
    pytest.skip(
        "Real executor tests require skillforge_test database",
        allow_module_level=True,
    )


from backend.app.db.models import (  # noqa: E402 - Import after database safety guard
    Artifact,
    Compilation,
    Job,
    Project,
    SpecVersion,
)
from backend.app.db.session import SessionLocal  # noqa: E402 - Import after database safety guard


def load_valid_spec():
    path = (
        Path(__file__).parent
        / "fixtures"
        / "skillspec.yaml"
    )

    return json.loads(
        json.dumps(
            yaml.safe_load(
                path.read_text(encoding="utf-8-sig")
            ),
            default=str,
        )
    )


def test_real_compilation_executor(tmp_path, monkeypatch):
    monkeypatch.setenv("OTEL_ENABLED", "true")
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "none")
    project_id = uuid4()
    spec_id = uuid4()
    compilation_id = uuid4()
    job_id = uuid4()

    db = SessionLocal()

    try:
        project = Project(
            id=project_id,
            name=f"Real Executor Test {project_id}",
        )

        db.add(project)
        db.flush()

        spec_version = SpecVersion(
            id=spec_id,
            project_id=project_id,
            version_number=1,
            spec_data=load_valid_spec(),
        )

        db.add(spec_version)
        db.flush()

        compilation = Compilation(
            id=compilation_id,
            project_id=project_id,
            spec_version_id=spec_id,
            target_platform="claude_code",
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
            id=job_id,
            compilation_id=compilation_id,
            job_type="compiler_run",
            status="running",
            attempts=1,
        )

        db.add(job)

        # Commit so the separate process can read the records.
        db.commit()

        env = os.environ.copy()
        env["ARTIFACTS_DIR"] = str(tmp_path)

        with get_tracer().start_as_current_span(
            "test.compilation.parent"
        ) as parent:
            carrier = capture_trace_context()

            expected_trace_id = format(
                parent.get_span_context().trace_id,
                "032x",
            )

        assert carrier.get("traceparent")
        assert expected_trace_id != "0" * 32

        env["SKILLFORGE_JOB_TRACE_CONTEXT"] = json.dumps(carrier)
        env["OTEL_ENABLED"] = "true"
        env["OTEL_SDK_DISABLED"] = "false"
        env["OTEL_TRACES_EXPORTER"] = "none"
        env.pop("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", None)

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "backend.app.compilation_executor",
                str(job_id),
                "1",
            ],
            env=env,
            timeout=60,
            capture_output=True,
            text=True,
        )

        assert result.returncode == 0, (
            result.stdout + result.stderr
        )

        # Export a structured event from inside the executor span.
        assert expected_trace_id in result.stdout

        db.expire_all()

        job = db.get(Job, job_id)
        compilation = db.get(
            Compilation,
            compilation_id,
        )

        assert job is not None
        assert compilation is not None

        assert job.status == "completed", job.error_message
        assert job.attempts == 1
        assert job.error_message is None
        assert job.completed_at is not None
        assert job.next_attempt_at is None

        assert compilation.status == "completed"
        assert compilation.completed_at is not None

        artifacts = db.execute(
            select(Artifact).where(
                Artifact.compilation_id == compilation_id
            )
        ).scalars().all()

        assert artifacts

        output_dir = tmp_path / str(compilation_id)

        workspace_dir = (
            tmp_path
            / "workspaces"
            / str(compilation_id)
        )

        assert (output_dir / "CLAUDE.md").is_file()
        assert (workspace_dir / "CLAUDE.md").is_file()

        for artifact in artifacts:
            output_file = output_dir / artifact.file_path
            workspace_file = workspace_dir / artifact.file_path

            assert output_file.is_file()
            assert workspace_file.is_file()

            content = output_file.read_bytes()

            assert workspace_file.read_bytes() == content

            assert artifact.content_hash == (
                hashlib.sha256(content).hexdigest()
            )

    finally:
        db.rollback()

        try:
            db.execute(
                delete(Artifact).where(
                    Artifact.compilation_id == compilation_id
                )
            )

            db.execute(
                delete(Job).where(Job.id == job_id)
            )

            db.execute(
                delete(Compilation).where(
                    Compilation.id == compilation_id
                )
            )

            db.execute(
                delete(SpecVersion).where(
                    SpecVersion.id == spec_id
                )
            )

            db.execute(
                delete(Project).where(
                    Project.id == project_id
                )
            )

            db.commit()

        except Exception:
            db.rollback()
            raise

        finally:
            db.close()