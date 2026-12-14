import os
import subprocess
import sys
from unittest.mock import MagicMock

import pytest

from backend.app import worker


def test_executor_success_with_heartbeat():
    heartbeat = MagicMock()

    worker.run_with_heartbeat(
        [sys.executable, "-c", "print('OK')"],
        os.environ.copy(),
        10,
        heartbeat,
    )

    heartbeat.beat.assert_called()


def test_executor_failure_with_heartbeat():
    heartbeat = MagicMock()

    with pytest.raises(subprocess.CalledProcessError) as exc:
        worker.run_with_heartbeat(
            [sys.executable, "-c", "raise SystemExit(7)"],
            os.environ.copy(),
            10,
            heartbeat,
        )

    assert exc.value.returncode == 7


def test_executor_timeout_with_heartbeat():
    heartbeat = MagicMock()

    with pytest.raises(subprocess.TimeoutExpired):
        worker.run_with_heartbeat(
            [
                sys.executable,
                "-c",
                "import time; time.sleep(30)",
            ],
            os.environ.copy(),
            1,
            heartbeat,
        )


def test_heartbeat_during_long_execution(monkeypatch):
    heartbeat = MagicMock()

    monkeypatch.setattr(
        worker, "HEARTBEAT_INTERVAL", 0.1
    )

    worker.run_with_heartbeat(
        [
            sys.executable,
            "-c",
            "import time; time.sleep(0.8)",
        ],
        os.environ.copy(),
        10,
        heartbeat,
    )

    assert heartbeat.beat.call_count >= 2
