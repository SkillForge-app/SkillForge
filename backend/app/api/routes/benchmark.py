from backend.app.schemas.safety import SafetyErrorResponse
from uuid import UUID

from backend.app.pipeline.spec_safety_adapter import ensure_manual_spec_safe
from backend.app.services.moderation_blocklist import (
    ensure_spec_not_blocked,
    lock_moderation_transaction,
)

from datetime import datetime, timezone

from backend.app.core.config import settings
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.schemas.common import ErrorResponse, ValidationErrorResponse
from backend.app.db.models import (
    EvaluationExperiment,
    EvaluationRun,
    EvaluationTask,
    Repository,
    SpecVersion,
)
from backend.app.core.trace_context import capture_trace_context
from backend.app.core.benchmark_security import (
    validate_benchmark_config,
    validate_dataset_version,
)
from backend.app.db.session import get_db
from backend.app.db.models import User
from backend.app.core.auth_dependencies import get_current_user, require_admin
from backend.app.services.usage_limits import enforce_user_quota
from backend.app.queues import skills_queue
from backend.app.services.queue_failure import handle_queue_failure
from backend.app.schemas.benchmark import (
    BenchmarkTaskCreate,
    BenchmarkTaskResponse,
    BenchmarkRunCreate,
    BenchmarkRunResponse,
)

router = APIRouter(
    prefix="/api/v1/benchmark",
    tags=["Benchmark"],
    dependencies=[Depends(require_admin)],
    responses={
        401: {
            "model": ErrorResponse,
            "description": "Authentication required",
        },
        403: {
            "model": ErrorResponse,
            "description": "Admin access required",
        },
    },
)


@router.post(
    "/tasks",
    response_model=BenchmarkTaskResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {"model": ErrorResponse, "description": 'Benchmark task already exists'},
    },
)
def create_benchmark_task(
    payload: BenchmarkTaskCreate,
    db: Session = Depends(get_db),
):
    task = EvaluationTask(**payload.model_dump())
    db.add(task)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A benchmark task with this name and task type already exists.",
        )

    db.refresh(task)
    return task


@router.get("/tasks", response_model=list[BenchmarkTaskResponse])
def list_benchmark_tasks(db: Session = Depends(get_db)):
    return (
        db.query(EvaluationTask)
        .order_by(EvaluationTask.created_at.desc())
        .all()
    )


@router.post(
    "/runs",
    response_model=BenchmarkRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={

        401: {
            "model": ErrorResponse,
            "description": "Authentication required",
        },
        403: {
            "model": ErrorResponse,
            "description": "Admin access required",
        },
        404: {
            "model": ErrorResponse,
            "description": "Referenced resource not found",
        },
        409: {
            "model": ErrorResponse,
            "description": "Skill content is under moderation",
        },
        422: {
            "model": SafetyErrorResponse | ErrorResponse | ValidationErrorResponse,
            "description": "Invalid request, configuration or safety rejection",
        },
        429: {
            "model": SafetyErrorResponse | ErrorResponse,
            "description": "Skill budget or user quota exceeded",
            "headers": {
                "Retry-After": {"schema": {"type": "integer"}},
            },
        },
        503: {
            "model": SafetyErrorResponse | ErrorResponse,
            "description": "Safety provider or worker queue unavailable",
        },
    },
)
def create_benchmark_run(
    payload: BenchmarkRunCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _admin: User = Depends(require_admin),
) -> EvaluationRun:
    return queue_benchmark_run(payload, db, user)


def queue_benchmark_run(
    payload: BenchmarkRunCreate,
    db: Session,
    user: User,
) -> EvaluationRun:
    """Create and enqueue a benchmark run after route authorization."""
    if payload.live and not settings.EVALUATION_LIVE_ENABLED:
        raise HTTPException(
            status_code=403,
            detail="Live evaluation is disabled.",
        )

    task = db.get(EvaluationTask, payload.task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Benchmark task not found.",
        )

    spec_version = db.get(SpecVersion, payload.spec_version_id)
    if spec_version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Spec version not found.",
        )

    repository = None

    if payload.repository_id is not None:
        repository = db.get(Repository, payload.repository_id)

        if repository is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Repository not found.",
            )

        if repository.project_id != spec_version.project_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "Repository must belong to the same project "
                    "as the spec version."
                ),
            )

    if payload.experiment_id is not None:
        experiment = db.get(EvaluationExperiment, payload.experiment_id)

        if experiment is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Experiment not found.",
            )

    try:
        config = dict(task.config or {})
        config.update(payload.config)

        validate_benchmark_config(config)

        if task.dataset_version is not None:
            validate_dataset_version(task.dataset_version)

    except ValueError:
        raise HTTPException(
            status_code=422,
            detail="Invalid benchmark configuration.",
        ) from None

    enforce_user_quota(user.id)

    ensure_spec_not_blocked(db, spec_version.spec_data)

    screening = ensure_manual_spec_safe(spec_version.spec_data)

    lock_moderation_transaction(db)
    ensure_spec_not_blocked(db, spec_version.spec_data)

    run = EvaluationRun(
        safety_conditions=screening["conditions"],
        screening_usage=screening["usage"],
        task_id=payload.task_id,
        experiment_id=payload.experiment_id,
        spec_version_id=payload.spec_version_id,
        repository_id=payload.repository_id,
        platform=payload.platform,
        split=payload.split,
        live=payload.live,
        config=payload.config,
        status="queued",
    )

    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        skills_queue.enqueue(
            "backend.app.benchmark_worker.run_benchmark_job",
            str(run.id),
            job_timeout=settings.BENCHMARK_JOB_TIMEOUT_SECONDS,
            on_failure=handle_queue_failure,
            meta={"trace_context": capture_trace_context()},
        )
    except Exception:
        run.status = "failed"
        run.error_message = "queue_unavailable: Benchmark worker queue is unavailable."
        run.completed_at = datetime.now(timezone.utc)
        db.commit()

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Benchmark worker queue is unavailable.",
        ) from None

    return run


@router.get(
    "/runs/{run_id}",
    response_model=BenchmarkRunResponse,
    responses={
        404: {"model": ErrorResponse, "description": 'Benchmark run not found'},
    },
)
def get_benchmark_run(
    run_id: UUID,
    db: Session = Depends(get_db),
):
    run = db.get(EvaluationRun, run_id)

    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Benchmark run not found.",
        )

    return run
