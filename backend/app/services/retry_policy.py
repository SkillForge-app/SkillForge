from rq import Retry

from backend.app.core.config import settings


def validate_job_settings() -> None:
    if settings.JOB_MAX_ATTEMPTS < 1:
        raise ValueError(
            "JOB_MAX_ATTEMPTS must be at least 1"
        )

    if settings.JOB_TIMEOUT_SECONDS <= 0:
        raise ValueError(
            "JOB_TIMEOUT_SECONDS must be positive"
        )

    if settings.JOB_RETRY_DELAY_SECONDS < 0:
        raise ValueError(
            "JOB_RETRY_DELAY_SECONDS cannot be negative"
        )

    if (
        settings.JOB_RETRY_MAX_DELAY_SECONDS
        < settings.JOB_RETRY_DELAY_SECONDS
    ):
        raise ValueError(
            "Maximum retry delay cannot be less "
            "than the initial retry delay"
        )

    if settings.JOB_POLL_INTERVAL_SECONDS <= 0:
        raise ValueError(
            "JOB_POLL_INTERVAL_SECONDS must be positive"
        )


def should_retry(attempts: int) -> bool:
    validate_job_settings()

    return attempts < settings.JOB_MAX_ATTEMPTS


def get_retry_delay(attempts: int) -> int:
    validate_job_settings()

    if attempts < 1:
        raise ValueError(
            "Attempts must be at least 1"
        )

    delay = (
        settings.JOB_RETRY_DELAY_SECONDS
        * (3 ** (attempts - 1))
    )

    return int(
        min(
            delay,
            settings.JOB_RETRY_MAX_DELAY_SECONDS,
        )
    )


def build_rq_retry() -> Retry | None:
    validate_job_settings()

    max_retries = settings.JOB_MAX_ATTEMPTS - 1

    if max_retries == 0:
        return None

    intervals = [
        get_retry_delay(attempt)
        for attempt in range(1, max_retries + 1)
    ]

    return Retry(
        max=max_retries,
        interval=intervals,
    )