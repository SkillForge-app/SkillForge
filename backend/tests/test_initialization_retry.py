from unittest.mock import Mock

import pytest
from rq.timeouts import JobTimeoutException

from backend.app.services import initialization_retry
from backend.app.core.config import settings


@pytest.fixture(autouse=True)
def retry_settings(monkeypatch):
    monkeypatch.setattr(settings, "JOB_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(settings, "JOB_RETRY_DELAY_SECONDS", 10)
    monkeypatch.setattr(settings, "JOB_RETRY_MAX_DELAY_SECONDS", 30)


def test_retry_succeeds_after_transient_failure(monkeypatch):
    sleep = Mock()
    monkeypatch.setattr(initialization_retry.time, "sleep", sleep)

    operation = Mock(
        side_effect=[ConnectionError("Temporary failure"), "ready"]
    )

    assert initialization_retry.retry_initialization(operation) == "ready"
    assert operation.call_count == 2
    sleep.assert_called_once_with(10)


def test_retry_stops_after_max_attempts(monkeypatch):
    sleep = Mock()
    monkeypatch.setattr(initialization_retry.time, "sleep", sleep)

    operation = Mock(side_effect=ConnectionError("Unavailable"))

    with pytest.raises(ConnectionError):
        initialization_retry.retry_initialization(operation)

    assert operation.call_count == 3
    assert [call.args[0] for call in sleep.call_args_list] == [10, 30]


@pytest.mark.parametrize(
    "error",
    [ValueError("Invalid configuration"), JobTimeoutException("Timed out")],
)
def test_non_retryable_errors_are_not_retried(monkeypatch, error):
    sleep = Mock()
    monkeypatch.setattr(initialization_retry.time, "sleep", sleep)

    operation = Mock(side_effect=error)

    with pytest.raises(type(error)):
        initialization_retry.retry_initialization(operation)

    assert operation.call_count == 1
    sleep.assert_not_called()
