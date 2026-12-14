import argparse
import logging
import os
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select

from backend.app.compilation_executor import LOCK_BUSY_EXIT_CODE
from backend.app.core.config import settings
from backend.app.core.job_platform import classify_platform
from backend.app.core.job_observability import (
    JobObservation,
    observe_job,
    sanitize_trace_carrier,
)
from backend.app.core.trace_context import capture_trace_context
from backend.app.db.models import Compilation, Job
from backend.app.db.session import SessionLocal, engine
from backend.app.services.worker_heartbeat import (
    HEARTBEAT_INTERVAL,
    WorkerHeartbeat,
)
from backend.app.services.job_lock import acquire_job_lock
from backend.app.services.job_service import claim_next_job
from backend.app.services.output_cleanup import cleanup_compilation_output
from backend.app.services.retry_policy import (
    get_retry_delay,
    should_retry,
    validate_job_settings,
)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

logger = logging.getLogger("skillforge.worker")


def handle_execution_failure(
    job_id: UUID,
    attempt: int,
    reason: str,
    retryable: bool = True,
) -> bool:
    """Update job state only when no executor owns the lock."""

    with acquire_job_lock(engine, job_id) as acquired:
        if not acquired:
            logger.warning(
                "Job %s still has an active executor",
                job_id,
            )
            return False

        db = SessionLocal()

        try:
            job = db.execute(
                select(Job)
                .where(Job.id == job_id)
                .with_for_update()
            ).scalar_one_or_none()

            if (
                job is None
                or job.status != "running"
                or job.attempts != attempt
            ):
                return False

            compilation = db.execute(
                select(Compilation)
                .where(
                    Compilation.id == job.compilation_id
                )
                .with_for_update()
            ).scalar_one_or_none()

            if compilation is None:
                raise RuntimeError(
                    "Associated compilation was not found."
                )

            if compilation.status != "running":
                logger.warning(
                    "Compilation state changed for job %s",
                    job_id,
                )
                return False

            try:
                cleanup_compilation_output(compilation.id)

            except (OSError, ValueError) as cleanup_error:
                retryable = False

                reason += (
                    f"; Output cleanup failed: {cleanup_error}"
                )

                logger.error(
                    "Output cleanup failed for job %s",
                    job_id,
                )

            now = datetime.now(timezone.utc)

            job.error_message = reason
            compilation.error_message = reason

            if retryable and should_retry(job.attempts):
                delay = get_retry_delay(job.attempts)

                job.status = "queued"
                job.completed_at = None

                job.next_attempt_at = (
                    now + timedelta(seconds=delay)
                )

                compilation.status = "pending"
                compilation.completed_at = None

                logger.warning(
                    "Job %s scheduled for retry in %s seconds",
                    job_id,
                    delay,
                )

            else:
                job.status = "failed"
                job.completed_at = now
                job.next_attempt_at = None

                compilation.status = "failed"
                compilation.completed_at = now

                logger.error(
                    "Job %s failed: %s",
                    job_id,
                    reason,
                )

            db.commit()
            return True

        except Exception:
            db.rollback()
            raise

        finally:
            db.close()


def process_one_job(
    heartbeat: WorkerHeartbeat | None = None,
) -> bool:
    """Claim and execute one compilation job."""

    validate_job_settings()

    db = SessionLocal()

    try:
        job = claim_next_job(db)

        if job is None:
            return False

        job_id = job.id
        attempt = job.attempts
        carrier = sanitize_trace_carrier(job.trace_context)
        compilation_id = job.compilation_id

    except Exception:
        logger.error("Could not claim a job")
        return False

    finally:
        db.close()

    with observe_job(
        "compilation",
        str(job_id),
        carrier,
    ) as observation:
        observation.platform = _read_compilation_platform(
            compilation_id
        )

        return _execute_claimed_job(
            job_id,
            attempt,
            observation,
            heartbeat,
        )


def _read_compilation_platform(compilation_id: UUID) -> str:
    try:
        db = SessionLocal()
        try:
            compilation = db.get(Compilation, compilation_id)

            if compilation is None:
                return "unknown"

            return classify_platform(compilation.target_platform)
        finally:
            db.close()
    except Exception:
        logger.warning("Compilation platform observation unavailable")
        return "unknown"


def run_with_heartbeat(
    command: list[str],
    env: dict[str, str],
    timeout: float,
    heartbeat: WorkerHeartbeat,
) -> None:
    deadline = time.monotonic() + timeout

    heartbeat.beat(force=True)

    with subprocess.Popen(command, env=env) as process:
        try:
            while True:
                remaining = deadline - time.monotonic()

                if remaining <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)

                try:
                    returncode = process.wait(
                        timeout=min(HEARTBEAT_INTERVAL, remaining)
                    )
                except subprocess.TimeoutExpired:
                    heartbeat.beat()
                    continue

                if returncode != 0:
                    raise subprocess.CalledProcessError(
                        returncode, command
                    )

                return

        except BaseException:
            if process.poll() is None:
                process.kill()
            process.wait()
            raise


def _execute_claimed_job(
    job_id: UUID,
    attempt: int,
    observation: JobObservation,
    heartbeat: WorkerHeartbeat | None = None,
) -> bool:
    logger.info(
        "Processing job %s, attempt %s",
        job_id,
        attempt,
    )

    command = [
        sys.executable,
        "-m",
        "backend.app.compilation_executor",
        str(job_id),
        str(attempt),
    ]

    env = os.environ.copy()
    env["SKILLFORGE_JOB_TRACE_CONTEXT"] = json.dumps(
        capture_trace_context()
    )

    try:
        if heartbeat is None:
            subprocess.run(
                command,
                timeout=settings.JOB_TIMEOUT_SECONDS,
                check=True,
                env=env,
            )
        else:
            run_with_heartbeat(
                command,
                env,
                settings.JOB_TIMEOUT_SECONDS,
                heartbeat,
            )

        handle_execution_failure(
            job_id,
            attempt,
            "Executor exited without updating job state.",
            retryable=False,
        )

        try:
            db = SessionLocal()
            try:
                current_job = db.get(Job, job_id)

                if (
                    current_job is not None
                    and current_job.attempts == attempt
                ):
                    if current_job.status in {"completed", "failed"}:
                        observation.status = current_job.status

                        if current_job.status == "completed":
                            observation.cost_usd = 0.0
                    elif current_job.status == "queued":
                        observation.status = "retry_later"
            finally:
                db.close()
        except Exception:
            logger.warning("Compilation observation unavailable")

        logger.info(
            "Executor finished for job %s",
            job_id,
        )

    except subprocess.TimeoutExpired:
        observation.status = "timeout"
        reason = (
            f"Job exceeded timeout of "
            f"{settings.JOB_TIMEOUT_SECONDS} seconds."
        )

        logger.warning(
            "Job %s timed out",
            job_id,
        )

        handle_execution_failure(
            job_id,
            attempt,
            reason,
        )

    except subprocess.CalledProcessError as exc:
        observation.status = "failed"
        if exc.returncode == LOCK_BUSY_EXIT_CODE:
            observation.status = "skipped"
            logger.warning(
                "Job %s is locked by another executor",
                job_id,
            )
            return True

        handle_execution_failure(
            job_id,
            attempt,
            f"Executor exited with code {exc.returncode}.",
        )

    except OSError:
        observation.status = "failed"
        logger.error(
            "Could not start executor for job %s",
            job_id,
        )

        handle_execution_failure(
            job_id,
            attempt,
            "Could not start compilation executor.",
        )

    return True


def main() -> None:
    from backend.app.core.worker_logging import configure_worker_logging

    configure_worker_logging()

    validate_job_settings()

    parser = argparse.ArgumentParser(
        description="SkillForge background worker"
    )

    parser.add_argument(
        "--poll-interval",
        type=float,
        default=settings.JOB_POLL_INTERVAL_SECONDS,
        help="Seconds between queue checks",
    )

    parser.add_argument(
        "--once",
        action="store_true",
        help="Process at most one job and exit",
    )

    args = parser.parse_args()

    if args.poll_interval <= 0:
        parser.error("--poll-interval must be positive")

    logger.info("SkillForge worker started")

    logger.info(
        "Job timeout: %s seconds",
        settings.JOB_TIMEOUT_SECONDS,
    )

    logger.info(
        "Maximum attempts: %s",
        settings.JOB_MAX_ATTEMPTS,
    )

    heartbeat = WorkerHeartbeat()

    try:
        while True:
            heartbeat.beat()

            try:
                from backend.app.services.job_recovery import recover_stuck_jobs

                recovered = recover_stuck_jobs()

                if recovered:
                    logger.info(
                        "Recovered %s stuck jobs",
                        recovered,
                    )

                processed = process_one_job(heartbeat)

            except Exception:
                logger.error(
                    "Worker failed while processing a job"
                )
                processed = False

            if args.once:
                break

            if not processed:
                deadline = time.monotonic() + args.poll_interval

                while time.monotonic() < deadline:
                    heartbeat.beat()
                    time.sleep(
                        max(
                            0,
                            min(
                                HEARTBEAT_INTERVAL,
                                deadline - time.monotonic(),
                            ),
                        )
                    )

    except KeyboardInterrupt:
        logger.info("Worker stopped")

    finally:
        heartbeat.close()


if __name__ == "__main__":
    main()