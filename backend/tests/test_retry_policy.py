import pytest

from backend.app.core.config import settings
from backend.app.services.retry_policy import (
    build_rq_retry,
    get_retry_delay,
    should_retry,
    validate_job_settings,
)


@pytest.fixture(autouse=True)
def configure_job_settings(monkeypatch):
    monkeypatch.setattr(
        settings, "JOB_MAX_ATTEMPTS", 3
    )
    monkeypatch.setattr(
        settings, "JOB_TIMEOUT_SECONDS", 300
    )
    monkeypatch.setattr(
        settings, "JOB_RETRY_DELAY_SECONDS", 10
    )
    monkeypatch.setattr(
        settings, "JOB_RETRY_MAX_DELAY_SECONDS", 30
    )
    monkeypatch.setattr(
        settings, "JOB_POLL_INTERVAL_SECONDS", 3
    )


def test_valid_job_settings():
    validate_job_settings()


def test_first_attempt_can_retry():
    assert should_retry(1) is True


def test_second_attempt_can_retry():
    assert should_retry(2) is True


def test_third_attempt_cannot_retry():
    assert should_retry(3) is False


def test_first_retry_delay():
    assert get_retry_delay(1) == 10


def test_second_retry_delay():
    assert get_retry_delay(2) == 30


def test_retry_delay_is_capped():
    assert get_retry_delay(5) == 30


def test_invalid_attempt_number():
    with pytest.raises(ValueError):
        get_retry_delay(0)


def test_rq_retry_configuration():
    retry = build_rq_retry()

    assert retry is not None
    assert retry.max == 2
    assert retry.intervals == [10, 30]


def test_retries_disabled(monkeypatch):
    monkeypatch.setattr(
        settings, "JOB_MAX_ATTEMPTS", 1
    )

    assert build_rq_retry() is None
    assert should_retry(1) is False


@pytest.mark.parametrize(
    "name,value",
    [
        ("JOB_MAX_ATTEMPTS", 0),
        ("JOB_TIMEOUT_SECONDS", 0),
        ("JOB_RETRY_DELAY_SECONDS", -1),
        ("JOB_RETRY_MAX_DELAY_SECONDS", 5),
        ("JOB_POLL_INTERVAL_SECONDS", 0),
    ],
)
def test_invalid_job_settings(
    monkeypatch, name, value
):
    monkeypatch.setattr(settings, name, value)

    with pytest.raises(ValueError):
        validate_job_settings()