import logging
import os

from rq import SimpleWorker, Worker

from backend.app.queues import redis_connection, skills_queue
from backend.app.services.retry_policy import validate_job_settings


logger = logging.getLogger("skillforge.worker_runtime")


def run_queue_worker() -> None:
    from backend.app.core.worker_logging import configure_worker_logging

    configure_worker_logging()

    validate_job_settings()

    worker_class = (
        SimpleWorker if os.name == "nt" else Worker
    )

    logger.info("SkillForge queue worker started")
    logger.info("Worker type: %s", worker_class.__name__)
    logger.info("Queue: %s", skills_queue.name)
    logger.info("Job scheduler enabled")

    worker = worker_class(
        [skills_queue],
        connection=redis_connection,
    )

    worker.work(with_scheduler=True)