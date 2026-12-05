from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.db.models import Compilation, Job
from backend.app.services.retry_policy import validate_job_settings


def claim_next_job(db: Session) -> Job | None:
    """Atomically claim the oldest eligible compiler job."""

    validate_job_settings()

    try:
        now = datetime.now(timezone.utc)

        statement = (
            select(Job)
            .where(
                Job.status == "queued",
                Job.job_type == "compiler_run",
                or_(
                    Job.next_attempt_at.is_(None),
                    Job.next_attempt_at <= now,
                ),
            )
            .order_by(
                Job.created_at.asc(),
                Job.id.asc(),
            )
            .with_for_update(skip_locked=True)
            .limit(1)
        )

        job = db.execute(statement).scalars().first()

        if job is None:
            db.commit()
            return None

        compilation = db.get(
            Compilation,
            job.compilation_id,
        )

        if compilation is None:
            job.status = "failed"
            job.error_message = (
                "Associated compilation was not found."
            )
            job.completed_at = now
            job.next_attempt_at = None

            db.commit()
            return None

        if compilation.status not in ("pending", "running"):
            job.status = "failed"
            job.error_message = (
                "Compilation is not in a processable state."
            )
            job.completed_at = now
            job.next_attempt_at = None

            db.commit()
            return None

        if job.attempts >= settings.JOB_MAX_ATTEMPTS:
            reason = (
                job.error_message
                or "Maximum job attempts exceeded."
            )

            job.status = "failed"
            job.error_message = reason
            job.completed_at = now
            job.next_attempt_at = None

            compilation.status = "failed"
            compilation.error_message = reason
            compilation.completed_at = now

            db.commit()
            return None

        job.status = "running"
        job.attempts += 1
        job.started_at = now
        job.completed_at = None
        job.next_attempt_at = None
        job.error_message = None

        compilation.status = "running"
        compilation.error_message = None
        compilation.completed_at = None

        db.commit()
        db.refresh(job)

        return job

    except Exception:
        db.rollback()
        raise