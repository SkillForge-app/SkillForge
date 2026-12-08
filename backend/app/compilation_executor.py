import argparse
import json
import os
import logging
from uuid import UUID

from opentelemetry.trace import Status, StatusCode

from backend.app.core.job_observability import sanitize_trace_carrier
from backend.app.core.structured_logging import log_event
from backend.app.core.trace_context import restore_trace_context
from backend.app.core.tracing import flush_tracing, get_tracer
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

            raw_context = os.environ.pop(
                "SKILLFORGE_JOB_TRACE_CONTEXT",
                "",
            )

            carrier = sanitize_trace_carrier(job.trace_context)

            if raw_context and len(raw_context) <= 2048:
                try:
                    parsed = sanitize_trace_carrier(
                        json.loads(raw_context)
                    )

                    if parsed.get("traceparent"):
                        carrier = parsed

                except ValueError:
                    pass

            with restore_trace_context(carrier):
                tracer = get_tracer()

                with tracer.start_as_current_span(
                    "backend.compilation.execute",
                    record_exception=False,
                    set_status_on_exception=False,
                ) as span:
                    span.set_attribute("job.type", "compilation")
                    span.set_attribute("job.attempt", attempt)

                    log_event(
                        "backend_event",
                        job_type="compilation",
                        job_id=str(job_id),
                        attempt=attempt,
                        status="running",
                    )

                    try:
                        compile_job(db, job_id)

                        db.refresh(job)

                        span.set_attribute(
                            "job.status",
                            job.status,
                        )

                        if job.status == "failed":
                            span.set_status(
                                Status(StatusCode.ERROR)
                            )

                    except Exception:
                        span.set_status(
                            Status(StatusCode.ERROR)
                        )
                        raise

            return 0

        except Exception:
            db.rollback()

            logger.error(
                "Compilation executor failed for job %s",
                job_id,
            )

            raise

        finally:
            db.close()
            flush_tracing()


def main() -> None:
    from backend.app.core.worker_logging import configure_worker_logging

    configure_worker_logging()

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