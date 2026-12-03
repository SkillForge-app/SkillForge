import argparse
import logging
from uuid import UUID

from backend.app.db.models import Job
from backend.app.db.session import SessionLocal, engine
from backend.app.services.compilation_service import compile_job
from backend.app.services.job_lock import acquire_job_lock


logger = logging.getLogger("skillforge.compilation_executor")

LOCK_BUSY_EXIT_CODE = 75


def execute_job(job_id: UUID, attempt: int) -> int:
    with acquire_job_lock(engine, job_id) as acquired:
        if not acquired:
            logger.warning(
                "Job %s is already being executed",
                job_id,
            )
            return LOCK_BUSY_EXIT_CODE

        db = SessionLocal()

        try:
            job = db.get(Job, job_id)

            if job is None:
                logger.warning(
                    "Job %s no longer exists",
                    job_id,
                )
                return 0

            if job.status != "running":
                logger.warning(
                    "Job %s is no longer running",
                    job_id,
                )
                return 0

            if job.attempts != attempt:
                logger.warning(
                    "Ignoring stale execution for job %s: "
                    "expected attempt %s, current attempt %s",
                    job_id,
                    attempt,
                    job.attempts,
                )
                return 0

            logger.info(
                "Executing job %s, attempt %s",
                job_id,
                attempt,
            )

            compile_job(db, job_id)

            return 0

        except Exception:
            db.rollback()

            logger.exception(
                "Compilation executor failed for job %s",
                job_id,
            )

            raise

        finally:
            db.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="SkillForge isolated compilation executor"
    )

    parser.add_argument(
        "job_id",
        type=UUID,
        help="Compilation job UUID",
    )

    parser.add_argument(
        "attempt",
        type=int,
        help="Expected execution attempt number",
    )

    args = parser.parse_args()

    if args.attempt < 1:
        parser.error("Attempt must be at least 1")

    raise SystemExit(
        execute_job(args.job_id, args.attempt)
    )


if __name__ == "__main__":
    main()