from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


class Project(Base):
    __tablename__ = "projects"

    owner_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_projects_owner",
            ondelete="RESTRICT",
        ),
        nullable=True,
        index=True,
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )


class Repository(Base):
    __tablename__ = "repositories"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    project_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("projects.id", name="fk_repositories_project", ondelete="RESTRICT"),
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    repository_url: Mapped[str] = mapped_column(Text, nullable=False)
    default_branch: Mapped[str | None] = mapped_column(
        String(255), server_default=text("'main'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        Index("idx_repositories_project_id", "project_id"),
    )


class SpecVersion(Base):
    __tablename__ = "spec_versions"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    project_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("projects.id", name="fk_spec_versions_project"),
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    spec_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    descriptions: Mapped[dict[str, str]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    # {"references/<id>.md": Markdown} for every knowledge.references[].file of spec_data
    # (the AI design step's StepResult.reference_files).
    reference_files: Mapped[dict[str, str]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        UniqueConstraint("project_id", "version_number", name="uq_project_spec_version"),
        UniqueConstraint("id", "project_id", name="uq_spec_version_project"),
        CheckConstraint("version_number > 0", name="chk_spec_version_positive"),
        Index("idx_spec_versions_project_id", "project_id"),
    )


class Compilation(Base):
    __tablename__ = "compilations"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    project_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("projects.id", name="fk_compilations_project"),
        nullable=False,
    )
    spec_version_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    target_platform: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'pending'"),
    )
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        ForeignKeyConstraint(
            ["spec_version_id", "project_id"],
            ["spec_versions.id", "spec_versions.project_id"],
            name="fk_compilations_spec_version",
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')",
            name="chk_compilation_status",
        ),
        Index("idx_compilations_project_id", "project_id"),
        Index("idx_compilations_spec_version_id", "spec_version_id"),
    )


class Job(Base):
    __tablename__ = "jobs"

    safety_conditions: Mapped[list[str] | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    screening_usage: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )



    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    compilation_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("compilations.id", name="fk_jobs_compilation"),
        nullable=False,
    )
    job_type: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'queued'"),
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"),
    )
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    trace_context: Mapped[dict[str, str] | None] = mapped_column(
        JSONB,
        nullable=True,
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled')",
            name="chk_job_status",
        ),
        CheckConstraint("attempts >= 0", name="chk_job_attempts"),
        Index("idx_jobs_compilation_id", "compilation_id"),
        Index("idx_jobs_retry_schedule", "status", "job_type", "next_attempt_at"),
    )


class Artifact(Base):
    __tablename__ = "artifacts"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    compilation_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("compilations.id", name="fk_artifacts_compilation"),
        nullable=False,
    )
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_type: Mapped[str] = mapped_column(String(100), nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    storage_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        UniqueConstraint("compilation_id", "file_path", name="uq_artifact_compilation_path"),
        Index("idx_artifacts_compilation_id", "compilation_id"),
    )


class DesignRun(Base):
    """One run of the AI pipeline (analyze, clarify, design) for a project.

    A completed run points to the spec version it created. `analyzed` holds the analyzed request
    while the run waits for answers; it is cleared when the request is blocked.
    """

    __tablename__ = "design_runs"

    gap_check_enabled: Mapped[bool] = mapped_column(
        nullable=False,
        server_default=text("false"),
    )
    gap_result: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )
    gap_decision: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    safety_conditions: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )


    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    project_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("projects.id", name="fk_design_runs_project"),
        nullable=False,
    )
    request_text: Mapped[str] = mapped_column(Text, nullable=False)
    selected_targets: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"),
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'queued'"),
    )
    queue_job_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True,
    )
    step: Mapped[str | None] = mapped_column(String(30))
    analyzed: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    progress: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"),
    )
    issues: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"),
    )
    usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"),
    )
    user_message: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(100))
    spec_version_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("spec_versions.id", name="fk_design_runs_spec_version"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'needs_input', 'awaiting_decision', 'completed', "
            "'blocked', 'retry_later', 'failed')",
            name="chk_design_run_status",
        ),
        Index("idx_design_runs_project_id", "project_id"),
    )


# ---------------------------------------------------------------------------
# Evaluation Schema v2
# ---------------------------------------------------------------------------


class EvaluationTask(Base):
    """Reusable definition of an AI evaluation task."""

    __tablename__ = "evaluation_tasks"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    task_type: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    dataset_version: Mapped[str | None] = mapped_column(String(255))
    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        UniqueConstraint("name", "task_type", name="uq_evaluation_task_name_type"),
        Index("idx_evaluation_tasks_task_type", "task_type"),
    )


class EvaluationExperiment(Base):
    """Groups evaluation runs under a named experiment."""

    __tablename__ = "evaluation_experiments"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        Index("idx_evaluation_experiments_name", "name"),
    )


class EvaluationRun(Base):
    """A single execution of an evaluation task."""

    __tablename__ = "evaluation_runs"

    safety_conditions: Mapped[list[str] | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )

    screening_usage: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )



    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    task_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("evaluation_tasks.id", name="fk_evaluation_runs_task", ondelete="RESTRICT"),
        nullable=False,
    )
    experiment_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "evaluation_experiments.id",
            name="fk_evaluation_runs_experiment",
            ondelete="SET NULL",
        ),
    )
    spec_version_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "spec_versions.id",
            name="fk_evaluation_runs_spec_version",
            ondelete="RESTRICT",
        ),
    )
    repository_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "repositories.id",
            name="fk_evaluation_runs_repository",
            ondelete="RESTRICT",
        ),
    )
    platform: Mapped[str | None] = mapped_column(String(100))
    instructions_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default=text("'queued'"),
    )
    split: Mapped[str | None] = mapped_column(String(100))
    live: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))
    model: Mapped[str | None] = mapped_column(String(255))
    prompt_id: Mapped[str | None] = mapped_column(String(255))
    prompt_version: Mapped[int | None] = mapped_column(Integer)
    data_sources: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"),
    )
    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"),
    )
    report_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    summary: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"),
    )
    usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"),
    )
    gates: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"),
    )
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled')",
            name="chk_evaluation_run_status",
        ),
        CheckConstraint(
            "prompt_version IS NULL OR prompt_version > 0",
            name="chk_evaluation_run_prompt_version",
        ),
        Index("idx_evaluation_runs_task_id", "task_id"),
        Index("idx_evaluation_runs_experiment_id", "experiment_id"),
        Index("idx_evaluation_runs_status", "status"),
        Index("idx_evaluation_runs_created_at", "created_at"),
        Index("idx_evaluation_runs_repository_id", "repository_id"),
    )


class EvaluationArtifact(Base):
    """A report or raw output file generated by an evaluation run."""

    __tablename__ = "evaluation_artifacts"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("evaluation_runs.id", name="fk_evaluation_artifacts_run", ondelete="CASCADE"),
        nullable=False,
    )
    artifact_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    storage_url: Mapped[str | None] = mapped_column(Text)
    artifact_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        UniqueConstraint("run_id", "file_path", name="uq_evaluation_artifact_run_path"),
        Index("idx_evaluation_artifacts_run_id", "run_id"),
        Index("idx_evaluation_artifacts_type", "artifact_type"),
    )


class EvaluationScore(Base):
    """A numeric metric produced by an evaluation run."""

    __tablename__ = "evaluation_scores"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("evaluation_runs.id", name="fk_evaluation_scores_run", ondelete="CASCADE"),
        nullable=False,
    )
    metric_name: Mapped[str] = mapped_column(String(255), nullable=False)
    metric_value: Mapped[float] = mapped_column(Float, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        UniqueConstraint("run_id", "metric_name", name="uq_evaluation_score_run_metric"),
        Index("idx_evaluation_scores_run_id", "run_id"),
        Index("idx_evaluation_scores_metric_name", "metric_name"),
    )


# BE-02: SkillForge application database models

class User(Base):
    full_name: Mapped[str] = mapped_column(
        String(100), nullable=False, server_default=text("'User'")
    )
    is_active: Mapped[bool] = mapped_column(
        nullable=False, server_default=text("true")
    )

    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    email: Mapped[str] = mapped_column(
        String(320), nullable=False, unique=True,
    )
    password_hash: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str] = mapped_column(
        String(20), nullable=False,
        server_default=text("'user'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        Index("uq_users_email_lower", text("lower(email)"), unique=True),

        CheckConstraint(
            "role IN ('user', 'admin')",
            name="chk_user_role",
        ),
    )


class SkillRequest(Base):
    __tablename__ = "skill_requests"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True,
    )
    request_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False,
        server_default=text("'pending'"),
    )
    selected_targets: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"),
    )
    analyzed: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    questions: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"),
    )
    answers: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"),
    )
    cost_usd: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        server_default=text("0"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )


class Skill(Base):
    __tablename__ = "skills"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    # P2-6: NULL once the author deleted the account; the skill stays in the
    # registry with author_deleted_at set (chk_skill_author_deleted).
    user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True,
    )
    request_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "skill_requests.id",
            name="fk_skills_request",
            ondelete="SET NULL",
        ),
        index=True,
    )
    author_deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_public: Mapped[bool] = mapped_column(
        nullable=False, server_default=text("false"),
    )
    taken_down_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    # Historical administrator identity survives point-in-time restores.
    taken_down_by: Mapped[UUID | None] = mapped_column(
        nullable=True,
    )
    takedown_reason: Mapped[str | None] = mapped_column(Text)

    retention_hold: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        server_default="false",
    )
    retention_hold_reason: Mapped[str | None] = mapped_column(Text)


    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        CheckConstraint(
            "taken_down_at IS NULL OR is_public IS FALSE",
            name="chk_skill_takedown_private",
        ),
        CheckConstraint(
            "(taken_down_at IS NULL AND taken_down_by IS NULL "
            "AND takedown_reason IS NULL) OR "
            "(taken_down_at IS NOT NULL AND taken_down_by IS NOT NULL "
            "AND takedown_reason IS NOT NULL "
            "AND length(trim(takedown_reason)) BETWEEN 1 AND 1000)",
            name="chk_skill_takedown_metadata",
        ),
        CheckConstraint(
            "(user_id IS NULL) = (author_deleted_at IS NOT NULL)",
            name="chk_skill_author_deleted",
        ),
    )

    @property
    def author_deleted(self) -> bool:
        return self.author_deleted_at is not None


class SkillVersion(Base):
    __tablename__ = "skill_versions"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    skill_id: Mapped[UUID] = mapped_column(
        ForeignKey("skills.id"), nullable=False, index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    spec_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    retention_successful: Mapped[bool | None] = mapped_column(
        nullable=True,
    )
    retention_in_use: Mapped[bool | None] = mapped_column(
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "skill_id", "version_number",
            name="uq_skill_version_number",
        ),
        CheckConstraint(
            "version_number > 0",
            name="chk_skill_version_positive",
        ),
    )


class Package(Base):
    __tablename__ = "packages"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    skill_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("skill_versions.id"), nullable=False, index=True,
    )
    target_platform: Mapped[str] = mapped_column(
        String(100), nullable=False,
    )
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    deletion_status: Mapped[str] = mapped_column(
        String(30), nullable=False,
        server_default=text("'active'"),
    )
    pending_deletion_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )
    deletion_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"),
    )

    __table_args__ = (
        CheckConstraint(
            "deletion_status IN ('active', 'pending_deletion', 'deleted')",
            name="chk_registry_package_deletion_status",
        ),
        CheckConstraint(
            "deletion_attempts >= 0",
            name="chk_registry_package_deletion_attempts",
        ),
        CheckConstraint(
            "(deletion_status = 'active' AND pending_deletion_at IS NULL "
            "AND deleted_at IS NULL) OR "
            "(deletion_status = 'pending_deletion' "
            "AND pending_deletion_at IS NOT NULL AND deleted_at IS NULL) OR "
            "(deletion_status = 'deleted' "
            "AND pending_deletion_at IS NOT NULL "
            "AND deleted_at >= pending_deletion_at AND deleted_at IS NOT NULL)",
            name="chk_registry_package_deletion_dates",
        ),
        Index(
            "idx_registry_package_deletion_status",
            "deletion_status",
        ),
        UniqueConstraint(
            "skill_version_id", "target_platform",
            name="uq_package_version_platform",
        ),
    )


class Rating(Base):
    __tablename__ = "ratings"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True,
    )
    skill_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("skill_versions.id"), nullable=False, index=True,
    )
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    feedback: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id", "skill_version_id",
            name="uq_rating_user_version",
        ),
        CheckConstraint(
            "score BETWEEN 1 AND 5",
            name="chk_rating_score",
        ),
    )


class OAuthIdentity(Base):
    __tablename__ = "oauth_identities"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_user_id: Mapped[str] = mapped_column(
        String(255), nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "provider", "provider_user_id",
            name="uq_oauth_provider_identity",
        ),
        CheckConstraint(
            "provider IN ('github', 'google')",
            name="chk_oauth_provider",
        ),
    )


class CompilationPackage(Base):
    """A compiled skill package stored in object storage."""

    __tablename__ = "compilation_packages"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )

    compilation_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "compilations.id",
            name="fk_packages_compilation",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    object_key: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    checksum: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    size_bytes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    file_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        UniqueConstraint(
            "compilation_id",
            name="uq_packages_compilation",
        ),
        UniqueConstraint(
            "object_key",
            name="uq_packages_object_key",
        ),
        CheckConstraint(
            "size_bytes > 0",
            name="chk_packages_size_positive",
        ),
        CheckConstraint(
            "file_count > 0",
            name="chk_packages_file_count_positive",
        ),
        CheckConstraint(
            "checksum ~ '^[0-9a-f]{64}$'",
            name="chk_packages_checksum",
        ),
    )


class OptimizationRun(Base):
    """Track a skill optimization job and its results."""

    __tablename__ = "optimization_runs"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )

    spec_version_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "spec_versions.id",
            name="fk_optimization_runs_spec_version",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    evaluation_run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "evaluation_runs.id",
            name="fk_optimization_runs_evaluation",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    best_spec_version_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey(
            "spec_versions.id",
            name="fk_optimization_runs_best_spec",
            ondelete="RESTRICT",
        ),
    )

    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        server_default=text("'queued'"),
    )

    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )

    result_data: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB,
    )

    summary: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )

    usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )

    error_message: Mapped[str | None] = mapped_column(Text)

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled')",
            name="chk_optimization_run_status",
        ),
        Index(
            "idx_optimization_runs_spec_version_id",
            "spec_version_id",
        ),
        Index(
            "idx_optimization_runs_evaluation_run_id",
            "evaluation_run_id",
        ),
        Index("idx_optimization_runs_status", "status"),
        Index("idx_optimization_runs_created_at", "created_at"),
    )


class PackageDeletionReport(Base):
    """Durable record of a package deletion attempt."""

    __tablename__ = "package_deletion_reports"

    __table_args__ = (
        CheckConstraint(
            "result IN ('deleted', 'failed')",
            name="chk_package_deletion_report_result",
        ),
    )

    attempt_id: Mapped[UUID] = mapped_column(
        primary_key=True,
    )
    package_id: Mapped[UUID] = mapped_column(
        ForeignKey("packages.id"),
        nullable=False,
    )
    result: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    reported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )


class SafetyBlockLog(Base):
    """P0-1 (B-01): one row per request the safety screen blocked.

    It holds only ids, the stage, the error code, the harm category and the
    screen's usage: never the request text, the answers or any message. The ids
    are plain UUIDs without foreign keys, as in moderation_audit_log, so the
    record outlives a deleted project or run.
    """

    __tablename__ = "safety_block_log"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    project_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    design_run_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    stage: Mapped[str] = mapped_column(String(20), nullable=False)
    error_code: Mapped[str] = mapped_column(String(30), nullable=False)
    category: Mapped[str | None] = mapped_column(String(40))
    calls: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"),
    )
    input_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"),
    )
    output_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"),
    )
    cost_usd: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("0"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        CheckConstraint(
            "stage IN ('analyze', 'clarify')",
            name="chk_safety_block_stage",
        ),
        CheckConstraint(
            "error_code IN ('request_blocked', 'spec_rejected')",
            name="chk_safety_block_error_code",
        ),
        CheckConstraint(
            "calls >= 0 AND input_tokens >= 0 AND output_tokens >= 0",
            name="chk_safety_block_counts",
        ),
        CheckConstraint(
            "cost_usd >= 0 AND cost_usd < 'Infinity'::float8",
            name="chk_safety_block_cost",
        ),
        Index("idx_safety_block_user_created", "user_id", "created_at"),
        Index("idx_safety_block_project", "project_id"),
    )


class StorageDeletion(Base):
    """P2-6: a file a project or account delete left to remove.

    kind s3_package: an object key in the packages bucket. kind artifact_dir: a
    compilation id whose folders under ARTIFACTS_DIR go (output_cleanup.py).
    The API tries right after the commit; a failure stays here, with attempts
    and a short error, for `python -m backend.app.services.storage_purge`.
    """

    __tablename__ = "storage_deletions"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    target: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(String(20), nullable=False)
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"),
    )
    last_error: Mapped[str | None] = mapped_column(String(200))
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    __table_args__ = (
        UniqueConstraint("kind", "target", name="uq_storage_deletion_target"),
        CheckConstraint(
            "kind IN ('s3_package', 'artifact_dir')",
            name="chk_storage_deletion_kind",
        ),
        CheckConstraint(
            "reason IN ('project_deleted', 'account_deleted')",
            name="chk_storage_deletion_reason",
        ),
        CheckConstraint("attempts >= 0", name="chk_storage_deletion_attempts"),
        CheckConstraint(
            "length(target) BETWEEN 1 AND 1024",
            name="chk_storage_deletion_target",
        ),
        Index("idx_storage_deletions_due", "next_attempt_at"),
    )
