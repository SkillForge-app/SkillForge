"""P2-6 test helpers: a client on a rolled-back transaction, users, and a
project with one row in every table that belongs to it."""

from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.security import create_access_token, hash_password
from backend.app.db.models import (
    Artifact,
    Compilation,
    CompilationPackage,
    DesignRun,
    EvaluationRun,
    EvaluationTask,
    Job,
    OptimizationRun,
    Project,
    Repository,
    SafetyBlockLog,
    SpecVersion,
    User,
)
from backend.app.db.session import engine, get_db
from backend.app.main import app

# A fake password for test accounts only, never a real credential.
TEST_PASSWORD = "delete-test-" + "x" * 12
CHECKSUM = "a" * 64


@contextmanager
def api_client(base_url: str = "http://testserver"):
    with engine.connect() as connection:
        transaction = connection.begin()
        db = Session(bind=connection, join_transaction_mode="create_savepoint")

        def override_db():
            yield db

        app.dependency_overrides[get_db] = override_db

        try:
            with TestClient(app, base_url=base_url) as client:
                yield client, db
        finally:
            app.dependency_overrides.pop(get_db, None)
            db.close()
            transaction.rollback()


def make_user(
    db: Session,
    *,
    password: str | None = TEST_PASSWORD,
    role: str = "user",
    email: str | None = None,
) -> tuple[User, dict[str, str]]:
    user = User(
        email=email or f"{uuid4()}@example.com",
        full_name="P2-6 Test User",
        password_hash=hash_password(password) if password else None,
        role=role,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user, {"Authorization": f"Bearer {create_access_token(user.id)}"}


@dataclass
class ProjectTree:
    project_id: UUID
    spec_version_id: UUID
    compilation_id: UUID
    job_id: UUID
    artifact_id: UUID
    package_id: UUID
    object_key: str
    design_run_id: UUID
    repository_id: UUID
    evaluation_run_id: UUID
    candidate_spec_version_id: UUID
    optimization_run_id: UUID
    safety_block_id: UUID


def build_project_tree(
    db: Session,
    owner_id: UUID,
    *,
    design_status: str = "completed",
    job_status: str = "completed",
    evaluation_status: str = "completed",
    optimization_status: str = "completed",
) -> ProjectTree:
    project = Project(name=f"P2-6 {uuid4()}", owner_id=owner_id)
    db.add(project)
    db.flush()

    spec = SpecVersion(project_id=project.id, version_number=1, spec_data={"k": "v"})
    # BE-22: the best candidate an optimization run found, a later spec version.
    candidate = SpecVersion(
        project_id=project.id, version_number=2, spec_data={"k": "v2"}
    )
    repository = Repository(
        project_id=project.id,
        provider="github",
        repository_url="https://github.com/example/p2-6",
    )
    db.add_all([spec, candidate, repository])
    db.flush()

    compilation = Compilation(
        project_id=project.id,
        spec_version_id=spec.id,
        target_platform="claude",
        status="completed",
    )
    design = DesignRun(
        project_id=project.id,
        request_text="a private request text",
        status=design_status,
        spec_version_id=spec.id,
    )
    task = EvaluationTask(name=f"p2-6 {uuid4()}", task_type="benchmark")
    db.add_all([compilation, design, task])
    db.flush()

    object_key = f"{project.id}/{compilation.id}/{CHECKSUM}/package.zip"
    job = Job(compilation_id=compilation.id, job_type="compile", status=job_status)
    artifact = Artifact(
        compilation_id=compilation.id,
        file_path="SKILL.md",
        file_type="markdown",
    )
    package = CompilationPackage(
        compilation_id=compilation.id,
        object_key=object_key,
        checksum=CHECKSUM,
        size_bytes=1,
        file_count=1,
    )
    evaluation = EvaluationRun(
        task_id=task.id,
        spec_version_id=spec.id,
        repository_id=repository.id,
        status=evaluation_status,
    )
    block = SafetyBlockLog(
        user_id=owner_id,
        project_id=project.id,
        design_run_id=design.id,
        stage="analyze",
        error_code="request_blocked",
    )
    db.add_all([job, artifact, package, evaluation, block])
    db.flush()

    optimization = OptimizationRun(
        spec_version_id=spec.id,
        evaluation_run_id=evaluation.id,
        best_spec_version_id=candidate.id,
        status=optimization_status,
    )
    db.add(optimization)
    db.flush()

    return ProjectTree(
        project_id=project.id,
        spec_version_id=spec.id,
        compilation_id=compilation.id,
        job_id=job.id,
        artifact_id=artifact.id,
        package_id=package.id,
        object_key=object_key,
        design_run_id=design.id,
        repository_id=repository.id,
        evaluation_run_id=evaluation.id,
        candidate_spec_version_id=candidate.id,
        optimization_run_id=optimization.id,
        safety_block_id=block.id,
    )


def remaining(db: Session, tree: ProjectTree) -> dict[str, bool]:
    """Which of the tree's rows still exist (the safety block row is not
    part of the delete)."""
    db.expire_all()
    return {
        "project": db.get(Project, tree.project_id) is not None,
        "spec_version": db.get(SpecVersion, tree.spec_version_id) is not None,
        "compilation": db.get(Compilation, tree.compilation_id) is not None,
        "job": db.get(Job, tree.job_id) is not None,
        "artifact": db.get(Artifact, tree.artifact_id) is not None,
        "package": db.get(CompilationPackage, tree.package_id) is not None,
        "design_run": db.get(DesignRun, tree.design_run_id) is not None,
        "repository": db.get(Repository, tree.repository_id) is not None,
        "evaluation_run": db.get(EvaluationRun, tree.evaluation_run_id) is not None,
        "candidate_spec_version": (
            db.get(SpecVersion, tree.candidate_spec_version_id) is not None
        ),
        "optimization_run": (
            db.get(OptimizationRun, tree.optimization_run_id) is not None
        ),
    }
