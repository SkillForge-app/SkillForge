import logging
from datetime import datetime, timezone
from uuid import UUID

from backend.app.db.models import DesignRun, EvaluationRun, OptimizationRun
from backend.app.db.session import SessionLocal


logger = logging.getLogger(__name__)


def handle_queue_failure(
    job,
    connection,
    exc_type,
    exc_value,
    traceback,
) -> None:
    """Persist unexpected RQ execution failures."""

    if not job.args:
        logger.error(
            "Failed queue job %s has no run ID",
            job.id,
        )
        return

    try:
        run_id = UUID(str(job.args[0]))
    except (ValueError, TypeError):
        logger.error(
            "Invalid run ID for queue job %s",
            job.id,
        )
        return

    error_name = getattr(
        exc_type,
        "__name__",
        "ExecutionError",
    )

    is_timeout = "timeout" in error_name.lower()

    now = datetime.now(timezone.utc)

    db = SessionLocal()

    try:
        function_name = job.func_name

        if function_name in (
            "backend.app.services.design_runs.execute_start_job",
            "backend.app.services.design_runs.execute_answers_job",
        ):
            design_run = (
                db.query(DesignRun)
                .filter(DesignRun.id == run_id)
                .with_for_update()
                .first()
            )

            if design_run is None:
                return

            if design_run.status not in (
                "queued",
                "running",
            ):
                return

            if design_run.queue_job_id != job.id:
                logger.warning(
                    "Ignoring stale callback for design run %s (job %s)",
                    run_id,
                    job.id,
                )
                return

            design_run.status = "failed"

            design_run.error_code = (
                "job_timeout"
                if is_timeout
                else "worker_failure"
            )

            design_run.user_message = (
                "Design execution exceeded its time limit."
                if is_timeout
                else "Design execution failed unexpectedly."
            )

            design_run.updated_at = now
            design_run.completed_at = now

        elif function_name == (
            "backend.app.benchmark_worker.run_benchmark_job"
        ):
            benchmark_run = (
                db.query(EvaluationRun)
                .filter(EvaluationRun.id == run_id)
                .with_for_update()
                .first()
            )

            if benchmark_run is None:
                return

            if benchmark_run.status not in (
                "queued",
                "running",
            ):
                return

            benchmark_run.status = "failed"

            benchmark_run.error_message = (
                "job_timeout: Benchmark execution exceeded its time limit."
                if is_timeout
                else "worker_failure: Benchmark execution failed unexpectedly."
            )

            benchmark_run.completed_at = now

        elif function_name == (
            "backend.app.optimization_worker.run_optimization_job"
        ):
            optimization_run = (
                db.query(OptimizationRun)
                .filter(OptimizationRun.id == run_id)
                .with_for_update()
                .first()
            )

            if optimization_run is None:
                return

            if optimization_run.status not in ("queued", "running"):
                return

            optimization_run.status = "failed"

            optimization_run.error_message = (
                "job_timeout: Optimization exceeded its time limit."
                if is_timeout
                else "worker_failure: Optimization execution failed."
            )

            optimization_run.completed_at = now

        else:
            return

        db.commit()

        logger.error(
            "Queue job %s failed: %s",
            job.id,
            error_name,
        )

    except Exception:
        db.rollback()

        logger.error(
            "Could not persist queue failure for job %s",
            job.id,
        )

        raise

    finally:
        db.close()
