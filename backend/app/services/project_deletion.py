"""P2-6: delete a project and everything that belongs to it.

The order is written out here, and the foreign keys stay RESTRICT, so a table
added later that points at a project (or at its spec versions, compilations or
repositories) makes the delete fail loudly instead of cascading silently.
backend/tests/test_project_deletion.py reads pg_constraint and fails when such
a key is not covered by DELETE_ORDER.

Order, inside the caller's transaction, after the busy check has locked the
rows workers change:
  1. optimization_runs (BE-22) on the project's spec versions (as the spec
     or the best candidate) or on its evaluation runs
  2. evaluation_runs on the project's spec versions or repositories
     (evaluation_scores and evaluation_artifacts cascade)
  3. jobs, 4. artifacts, 5. compilation_packages, 6. compilations
  7. design_runs (they point at spec_versions, and hold request_text)
  8. spec_versions, 9. repositories, 10. the project
Files are queued in storage_deletions in the same transaction: each package
object key, each compilation's output folders and each evaluation run's
benchmark folder. The caller purges them after the commit
(storage_purge.purge_storage).

safety_block_log rows stay: they hold only ids, by the P0-1 design.
"""

from dataclasses import dataclass, field
from typing import Any, cast
from uuid import UUID

from sqlalchemy import ColumnElement, CursorResult, Delete, delete, or_, select, text, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from backend.app.api.coded_errors import CodedHTTPException
from backend.app.db.models import (
    Artifact,
    Compilation,
    CompilationPackage,
    DesignRun,
    EvaluationRun,
    Job,
    OptimizationRun,
    Project,
    Repository,
    SpecVersion,
    StorageDeletion,
)

# Work a worker may still pick up or is running: deleting under it would let
# the worker write into rows that are gone.
BUSY_DESIGN_STATUSES = frozenset({"queued", "running", "retry_later"})
BUSY_JOB_STATUSES = frozenset({"queued", "running"})
BUSY_EVALUATION_STATUSES = frozenset({"queued", "running"})
BUSY_OPTIMIZATION_STATUSES = frozenset({"queued", "running"})

# How long the delete waits for a row a worker holds, before answering busy.
LOCK_TIMEOUT = "5s"

# Tables removed, in this order. The FK coverage test checks every key that
# points at one of them comes from a table that is also in this list (or
# cascades, or is one the account delete handles).
DELETE_ORDER = (
    "optimization_runs",
    "evaluation_runs",
    "jobs",
    "artifacts",
    "compilation_packages",
    "compilations",
    "design_runs",
    "spec_versions",
    "repositories",
    "projects",
)

StorageReason = str  # 'project_deleted' | 'account_deleted'


@dataclass
class ProjectDeletion:
    project_id: UUID
    counts: dict[str, int] = field(default_factory=dict)
    storage_ids: list[UUID] = field(default_factory=list)


def project_busy() -> CodedHTTPException:
    return CodedHTTPException(
        status_code=409,
        detail="Project has work queued or running; try again when it finishes",
        error_code="project_busy",
    )


def set_lock_timeout(db: Session) -> None:
    db.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))


def lock_project(db: Session, project_id: UUID) -> Project | None:
    """Lock the project row: inserts that point at it (new runs, compilations)
    wait for the delete, and then fail on the missing project."""
    try:
        return db.scalar(
            select(Project).where(Project.id == project_id).with_for_update()
        )
    except OperationalError as exc:
        if is_lock_timeout(exc):
            raise project_busy() from None
        raise


def is_lock_timeout(exc: OperationalError) -> bool:
    return getattr(exc.orig, "sqlstate", None) == "55P03"


def ensure_not_busy(db: Session, project_id: UUID) -> None:
    """Lock the rows workers change and refuse while any of them is active.

    Locking (not only reading) them means a status change that races the
    delete either commits first, and is seen here, or waits and then finds its
    row gone.
    """
    try:
        design = db.execute(
            select(DesignRun.status)
            .where(DesignRun.project_id == project_id)
            .with_for_update()
        ).scalars().all()

        jobs = db.execute(
            select(Job.status)
            .join(Compilation, Compilation.id == Job.compilation_id)
            .where(Compilation.project_id == project_id)
            .with_for_update(of=Job)
        ).scalars().all()

        evaluations = db.execute(
            select(EvaluationRun.status)
            .where(evaluation_filter(project_id))
            .with_for_update()
        ).scalars().all()

        optimizations = db.execute(
            select(OptimizationRun.status)
            .where(optimization_filter(project_id))
            .with_for_update()
        ).scalars().all()
    except OperationalError as exc:
        if is_lock_timeout(exc):
            raise project_busy() from None
        raise

    if (
        BUSY_DESIGN_STATUSES.intersection(design)
        or BUSY_JOB_STATUSES.intersection(jobs)
        or BUSY_EVALUATION_STATUSES.intersection(evaluations)
        or BUSY_OPTIMIZATION_STATUSES.intersection(optimizations)
    ):
        raise project_busy()


def evaluation_filter(project_id: UUID) -> ColumnElement[bool]:
    spec_ids = select(SpecVersion.id).where(SpecVersion.project_id == project_id)
    repo_ids = select(Repository.id).where(Repository.project_id == project_id)

    return or_(
        EvaluationRun.spec_version_id.in_(spec_ids),
        EvaluationRun.repository_id.in_(repo_ids),
    )


def optimization_filter(project_id: UUID) -> ColumnElement[bool]:
    spec_ids = select(SpecVersion.id).where(SpecVersion.project_id == project_id)
    evaluation_ids = select(EvaluationRun.id).where(evaluation_filter(project_id))

    return or_(
        OptimizationRun.spec_version_id.in_(spec_ids),
        OptimizationRun.best_spec_version_id.in_(spec_ids),
        OptimizationRun.evaluation_run_id.in_(evaluation_ids),
    )


def queue_storage(
    db: Session,
    items: list[tuple[str, str]],
    reason: StorageReason,
) -> list[UUID]:
    if not items:
        return []

    rows = [
        {"kind": kind, "target": target, "reason": reason}
        for kind, target in dict.fromkeys(items)
    ]

    # A target already queued (an earlier delete that failed) keeps its row.
    statement = (
        insert(StorageDeletion)
        .values(rows)
        .on_conflict_do_nothing(constraint="uq_storage_deletion_target")
        .returning(StorageDeletion.id)
    )

    ids = list(db.execute(statement).scalars().all())

    pairs = [(row["kind"], row["target"]) for row in rows]
    existing = db.execute(
        select(StorageDeletion.id).where(
            tuple_(StorageDeletion.kind, StorageDeletion.target).in_(pairs)
        )
    ).scalars().all()

    return list(dict.fromkeys([*ids, *existing]))


def delete_project_rows(
    db: Session,
    project: Project,
    reason: StorageReason = "project_deleted",
) -> ProjectDeletion:
    """Delete the project's rows in DELETE_ORDER and queue its files.

    The caller has run ensure_not_busy in the same transaction and commits.
    """
    project_id = project.id
    result = ProjectDeletion(project_id=project_id)

    compilation_ids = list(
        db.execute(
            select(Compilation.id).where(Compilation.project_id == project_id)
        ).scalars().all()
    )

    evaluation_ids = list(
        db.execute(
            select(EvaluationRun.id).where(evaluation_filter(project_id))
        ).scalars().all()
    )

    object_keys = list(
        db.execute(
            select(CompilationPackage.object_key).where(
                CompilationPackage.compilation_id.in_(compilation_ids)
            )
        ).scalars().all()
    ) if compilation_ids else []

    storage: list[tuple[str, str]] = [("s3_package", key) for key in object_keys]

    for compilation_id in compilation_ids:
        storage.append(("artifact_dir", str(compilation_id)))
        storage.append(("artifact_dir", f"workspaces/{compilation_id}"))

    for run_id in evaluation_ids:
        storage.append(("artifact_dir", f"benchmark_runs/{run_id}"))

    def remove(name: str, statement: Delete) -> None:
        outcome = cast(CursorResult[Any], db.execute(statement))
        result.counts[name] = outcome.rowcount or 0

    # Before evaluation_runs: an optimization run points at its evaluation run.
    remove(
        "optimization_runs",
        delete(OptimizationRun).where(optimization_filter(project_id)),
    )

    if evaluation_ids:
        remove(
            "evaluation_runs",
            delete(EvaluationRun).where(EvaluationRun.id.in_(evaluation_ids)),
        )

    if compilation_ids:
        remove("jobs", delete(Job).where(Job.compilation_id.in_(compilation_ids)))
        remove(
            "artifacts",
            delete(Artifact).where(Artifact.compilation_id.in_(compilation_ids)),
        )
        remove(
            "compilation_packages",
            delete(CompilationPackage).where(
                CompilationPackage.compilation_id.in_(compilation_ids)
            ),
        )
        remove(
            "compilations",
            delete(Compilation).where(Compilation.id.in_(compilation_ids)),
        )

    remove(
        "design_runs",
        delete(DesignRun).where(DesignRun.project_id == project_id),
    )
    remove(
        "spec_versions",
        delete(SpecVersion).where(SpecVersion.project_id == project_id),
    )
    remove(
        "repositories",
        delete(Repository).where(Repository.project_id == project_id),
    )

    remove("projects", delete(Project).where(Project.id == project_id))

    result.storage_ids = queue_storage(db, storage, reason)

    return result
