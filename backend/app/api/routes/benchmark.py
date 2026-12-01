from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.db.models import (
    EvaluationExperiment,
    EvaluationRun,
    EvaluationTask,
    SpecVersion,
)
from backend.app.db.session import get_db
from backend.app.queues import skills_queue
from backend.app.schemas.benchmark import (
    BenchmarkTaskCreate,
    BenchmarkTaskResponse,
    BenchmarkRunCreate,
    BenchmarkRunResponse,
)

router = APIRouter(prefix="/api/v1/benchmark", tags=["Benchmark"])


@router.post(
    "/tasks",
    response_model=BenchmarkTaskResponse,
    status_code=status.HTTP_201_CREATED,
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
)
def create_benchmark_run(
    payload: BenchmarkRunCreate,
    db: Session = Depends(get_db),
):
    task = db.get(EvaluationTask, payload.task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Benchmark task not found.")

    spec_version = db.get(SpecVersion, payload.spec_version_id)
    if spec_version is None:
        raise HTTPException(status_code=404, detail="Spec version not found.")

    if payload.experiment_id is not None:
        experiment = db.get(EvaluationExperiment, payload.experiment_id)
        if experiment is None:
            raise HTTPException(status_code=404, detail="Experiment not found.")

    run = EvaluationRun(
        task_id=payload.task_id,
        experiment_id=payload.experiment_id,
        spec_version_id=payload.spec_version_id,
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
        )
    except Exception as exc:
        run.status = "failed"
        run.error_message = f"Could not enqueue benchmark run: {exc}"
        db.commit()
        raise HTTPException(
            status_code=503,
            detail="Benchmark worker queue is unavailable.",
        ) from exc

    return run


@router.get(
    "/runs/{run_id}",
    response_model=BenchmarkRunResponse,
)
def get_benchmark_run(
    run_id: str,
    db: Session = Depends(get_db),
):
    run = db.get(EvaluationRun, run_id)

    if run is None:
        raise HTTPException(status_code=404, detail="Benchmark run not found.")

    return run
