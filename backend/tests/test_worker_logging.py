import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.app.core import worker_logging
from backend.app.pipeline.core_adapter import PipelineUnavailable


@pytest.fixture(autouse=True)
def reset_handler(monkeypatch):
    monkeypatch.setattr(worker_logging, "_ai_handler", None)


def test_ai_logging_installed_once(monkeypatch):
    handler = logging.NullHandler()
    install = Mock(return_value=handler)

    module = SimpleNamespace(
        install_json_logs=install,
        LOGGERS=(),
    )

    monkeypatch.setattr(
        worker_logging,
        "import_ai_module",
        lambda name: module,
    )

    assert worker_logging.configure_worker_logging()
    assert worker_logging.configure_worker_logging()

    install.assert_called_once()


def test_missing_ai_dependency(monkeypatch):
    def unavailable(name):
        raise PipelineUnavailable("Unavailable")

    monkeypatch.setattr(
        worker_logging,
        "import_ai_module",
        unavailable,
    )

    assert worker_logging.configure_worker_logging() is False


def test_ai_logger_does_not_duplicate_records(monkeypatch):
    name = "skillforge.test.ai_logging"
    logger = logging.getLogger(name)

    monkeypatch.setattr(logger, "propagate", True)

    module = SimpleNamespace(
        install_json_logs=Mock(
            return_value=logging.NullHandler()
        ),
        LOGGERS=(name,),
    )

    monkeypatch.setattr(
        worker_logging,
        "import_ai_module",
        lambda name: module,
    )

    assert worker_logging.configure_worker_logging()
    assert logger.propagate is False
