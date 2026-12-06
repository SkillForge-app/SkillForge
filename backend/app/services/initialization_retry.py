import logging
import time
from collections.abc import Callable
from typing import TypeVar

from backend.app.services.retry_policy import (
    get_retry_delay,
    should_retry,
    validate_job_settings,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")


def retry_initialization(operation: Callable[[], T]) -> T:
    """Retry transient initialization failures before AI execution."""
    validate_job_settings()
    attempts = 0

    while True:
        attempts += 1

        try:
            return operation()

        except (ConnectionError, TimeoutError):
            if not should_retry(attempts):
                raise

            delay = get_retry_delay(attempts)

            logger.warning(
                "Initialization attempt %s failed; retrying in %s seconds",
                attempts,
                delay,
            )

            time.sleep(delay)
