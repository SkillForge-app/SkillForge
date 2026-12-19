import os
import subprocess
import sys
from unittest.mock import MagicMock, Mock

import pytest

from backend.app.services import retention_worker


@pytest.fixture
def worker_setup(monkeypatch):
    monkeypatch.setattr(
        retention_worker.settings,
        "RETENTION_MARKING_ENABLED",
        True,
    )

    db = MagicMock()
    session = MagicMock()
    session.return_value.__enter__.return_value = db

    marking = Mock()

    monkeypatch.setattr(
        retention_worker,
        "SessionLocal",
        session,
    )

    monkeypatch.setattr(
        retention_worker,
        "mark_pending_deletion",
        marking,
    )

    return db, marking


def test_retention_worker_commits(worker_setup):
    db, marking = worker_setup

    marking.return_value = ["package-1", "package-2"]

    assert retention_worker.run_retention_marking() == 2

    marking.assert_called_once_with(db)
    db.commit.assert_called_once()
    db.rollback.assert_not_called()


def test_retention_worker_no_candidates(worker_setup):
    db, marking = worker_setup

    marking.return_value = []

    assert retention_worker.run_retention_marking() == 0

    db.commit.assert_called_once()
    db.rollback.assert_not_called()


def test_retention_worker_rolls_back(worker_setup):
    db, marking = worker_setup

    marking.side_effect = RuntimeError("Marking failed")

    with pytest.raises(RuntimeError, match="Marking failed"):
        retention_worker.run_retention_marking()

    db.rollback.assert_called_once()
    db.commit.assert_not_called()


def test_retention_worker_commit_failure(worker_setup):
    db, marking = worker_setup

    marking.return_value = ["package-1"]
    db.commit.side_effect = RuntimeError("Commit failed")

    with pytest.raises(RuntimeError, match="Commit failed"):
        retention_worker.run_retention_marking()

    db.rollback.assert_called_once()


def test_disabled_worker_does_not_access_database(monkeypatch):
    session = Mock()
    marking = Mock()

    monkeypatch.setattr(
        retention_worker.settings,
        "RETENTION_MARKING_ENABLED",
        False,
    )
    monkeypatch.setattr(
        retention_worker, "SessionLocal", session
    )
    monkeypatch.setattr(
        retention_worker, "mark_pending_deletion", marking
    )

    assert retention_worker.run_retention_marking() == 0

    session.assert_not_called()
    marking.assert_not_called()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, False),
        ("false", False),
        ("", False),
        ("invalid", False),
        ("0", False),
        ("1", False),
        ("true", True),
        (" TRUE ", True),
    ],
)
def test_retention_marking_configuration(value, expected):
    env = os.environ.copy()
    env.pop("RETENTION_MARKING_ENABLED", None)

    if value is not None:
        env["RETENTION_MARKING_ENABLED"] = value

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from backend.app.core.config import settings; "
                "print(settings.RETENTION_MARKING_ENABLED)"
            ),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.strip().splitlines()[-1] == str(expected)
