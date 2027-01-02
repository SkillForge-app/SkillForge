"""Reference files stored with a spec version: compile jobs package them, and a spec version made
by hand carries the project's latest files at the paths it still lists."""

from backend.tests.database_guard import is_safe_test_database

import os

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
    Artifact,
    Compilation,
    Job,
    Project,
    SpecVersion,
)
from backend.app.services.compilation_service import compile_job  # noqa: E402
from backend.app.services.design_runs import (  # noqa: E402
    add_spec_version,
    carried_reference_files,
)
from backend.tests.reference_fixtures import (  # noqa: E402
    REFERENCE_FILES,
    spec_with_references,
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)


@pytest.fixture
def db():
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def running_job(db, platform: str, reference_files: dict[str, str]):
    project = Project(name="Reference Files Test")
    db.add(project)
    db.flush()
    version = add_spec_version(
        db, project.id, spec_with_references(), reference_files=reference_files
    )
    compilation = Compilation(
        project_id=project.id,
        spec_version_id=version.id,
        target_platform=platform,
        status="running",
    )
    db.add(compilation)
    db.flush()
    job = Job(
        safety_conditions=[],
        screening_usage={"cost_usd": 0.0, "calls": 0, "errors": 0},
        compilation_id=compilation.id,
        job_type="compiler_run",
        status="running",
        attempts=1,
    )
    db.add(job)
    db.commit()
    return job.id, compilation.id


@pytest.mark.parametrize(
    "platform,folder",
    [("claude_code", ".claude/skills/ai-engineer"), ("codex", ".agents/skills/ai-engineer")],
)
def test_a_compile_job_packages_the_stored_reference_files(
    db, tmp_path, monkeypatch, platform, folder
):
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)
    job_id, compilation_id = running_job(db, platform, REFERENCE_FILES)

    compile_job(db, job_id)

    job = db.get(Job, job_id)
    assert job.status == "completed", job.error_message
    paths = {
        artifact.file_path
        for artifact in db.execute(
            select(Artifact).where(Artifact.compilation_id == compilation_id)
        ).scalars()
    }
    for path in REFERENCE_FILES:
        assert path in paths
        assert f"{folder}/{path}" in paths


def test_a_compile_job_fails_when_a_listed_reference_file_is_missing(db, tmp_path, monkeypatch):
    from backend.app.core.config import settings

    monkeypatch.setattr(settings, "ARTIFACTS_DIR", tmp_path)
    one = {"references/rag-patterns.md": REFERENCE_FILES["references/rag-patterns.md"]}
    job_id, compilation_id = running_job(db, "claude_code", one)

    compile_job(db, job_id)

    assert db.get(Job, job_id).status == "failed"
    assert db.get(Compilation, compilation_id).status == "failed"
    assert not db.execute(
        select(Artifact).where(Artifact.compilation_id == compilation_id)
    ).scalars().all()


def test_reference_files_are_stored_with_the_spec_version(db):
    project = Project(name="Reference Files Storage")
    db.add(project)
    db.flush()
    version = add_spec_version(
        db, project.id, spec_with_references(), reference_files=REFERENCE_FILES
    )
    db.commit()
    db.expire_all()
    assert db.get(SpecVersion, version.id).reference_files == REFERENCE_FILES

    # No files given: an empty mapping, never NULL.
    bare = add_spec_version(db, project.id, spec_with_references())
    db.commit()
    db.expire_all()
    assert db.get(SpecVersion, bare.id).reference_files == {}


def test_a_hand_made_version_carries_the_latest_files_it_still_lists(db):
    project = Project(name="Reference Files Carry")
    db.add(project)
    db.flush()
    assert carried_reference_files(db, project.id, spec_with_references()) == {}

    add_spec_version(db, project.id, spec_with_references(), reference_files=REFERENCE_FILES)
    db.flush()

    edited = spec_with_references()
    edited["knowledge"]["references"] = edited["knowledge"]["references"][:1]
    assert carried_reference_files(db, project.id, edited) == {
        "references/rag-patterns.md": REFERENCE_FILES["references/rag-patterns.md"]
    }
    assert carried_reference_files(db, project.id, spec_with_references()) == REFERENCE_FILES
