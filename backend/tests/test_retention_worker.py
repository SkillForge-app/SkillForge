from unittest.mock import MagicMock, Mock

import pytest

from backend.app.services import retention_worker


@pytest.fixture
def worker_setup(monkeypatch):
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
