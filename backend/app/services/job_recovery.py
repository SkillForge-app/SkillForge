import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from backend.app.core.config import settings
from backend.app.db.models import Job
from backend.app.db.session import SessionLocal
from backend.app.services.retry_policy import validate_job_settings


logger = logging.getLogger("skillforge.job_recovery")


def recover_stuck_jobs() -> int:
    """Recover expired compiler jobs without active executors."""

    from backend.app.worker import handle_execution_failure

    validate_job_settings()

    cutoff = datetime.now(timezone.utc) - timedelta(
        seconds=settings.JOB_TIMEOUT_SECONDS + 30
    )

    db = SessionLocal()

    try:
        candidates = db.execute(
            select(Job.id, Job.attempts)
            .where(
                Job.status == "running",
                Job.job_type == "compiler_run",
                Job.started_at.is_not(None),
                Job.started_at <= cutoff,
            )
            .order_by(Job.started_at.asc())
        ).all()

    finally:
        db.close()

    recovered = 0

    for job_id, attempt in candidates:
        reason = (
            "Job execution expired before completion. "
            "The worker may have stopped unexpectedly."
        )

        updated = handle_execution_failure(
            job_id,
            attempt,
            reason,
        )

        if updated:
            recovered += 1

            logger.warning(
                "Recovered stuck job %s, attempt %s",
                job_id,
                attempt,
            )

    return recovered