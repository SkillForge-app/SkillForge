from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from backend.app.services import design_runs


@pytest.mark.parametrize(
    "run_status,expected_status,matching_id,expected",
    [
        ("queued", "queued", True, True),
        ("running", "running", True, True),
        ("queued", "queued", False, False),
        ("running", "running", False, False),
        ("completed", "queued", True, False),
        ("failed", "running", True, False),
        ("needs_input", "running", True, False),
    ],
)
def test_worker_execution_identity(
    monkeypatch,
    run_status,
    expected_status,
    matching_id,
    expected,
):
    run_id = uuid4()
    job_id = str(uuid4())

    run = SimpleNamespace(
        id=run_id,
        status=run_status,
        queue_job_id=job_id if matching_id else str(uuid4()),
    )

    db = MagicMock()
    db.get.return_value = run

    monkeypatch.setattr(
        design_runs,
        "session_scope",
        lambda: nullcontext(db),
    )

    monkeypatch.setattr(
        design_runs,
        "get_current_job",
        lambda: SimpleNamespace(id=job_id),
    )

    result = design_runs._is_current_queue_execution(
        run_id,
        expected_status,
    )

    assert result is expected


def test_worker_ignores_missing_run(monkeypatch):
    db = MagicMock()
    db.get.return_value = None

    monkeypatch.setattr(
        design_runs,
        "session_scope",
        lambda: nullcontext(db),
    )

    monkeypatch.setattr(
        design_runs,
        "get_current_job",
        lambda: SimpleNamespace(id=str(uuid4())),
    )

    assert not design_runs._is_current_queue_execution(
        uuid4(),
        "queued",
    )