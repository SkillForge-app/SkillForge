from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from backend.app.services import job_safety


@pytest.fixture
def safety(monkeypatch):
    lock = Mock()
    blocklist = Mock()

    monkeypatch.setattr(
        job_safety,
        "lock_moderation_transaction",
        lock,
    )

    monkeypatch.setattr(
        job_safety,
        "ensure_spec_not_blocked",
        blocklist,
    )

    return Mock(), lock, blocklist


def test_cleared_job_is_allowed(safety):
    db, lock, blocklist = safety
    spec = {"skill": {"name": "example"}}

    job_safety.ensure_job_safe(
        db, spec, [], {"cost_usd": 0.02}
    )

    lock.assert_called_once_with(db)
    blocklist.assert_called_once_with(db, spec)


def test_missing_clearance_is_rejected(safety):
    db, lock, blocklist = safety

    with pytest.raises(ValueError, match="no safety clearance"):
        job_safety.ensure_job_safe(
            db, {}, None, {"cost_usd": 0.02}
        )

    blocklist.assert_not_called()


def test_missing_usage_is_rejected(safety):
    db, lock, blocklist = safety

    with pytest.raises(ValueError):
        job_safety.ensure_job_safe(
            db, {}, [], None
        )

    blocklist.assert_not_called()


@pytest.mark.parametrize(
    "condition",
    [
        "authorized_use_only",
        "no_operational_harm",
        "professional_disclaimer",
        "crisis_resources",
        "privacy_protection",
        "age_appropriate",
    ],
)
def test_valid_conditional_job_is_allowed(safety, condition):
    db, lock, blocklist = safety

    job_safety.ensure_job_safe(
        db, {}, [condition], {"cost_usd": 0.02}
    )

    lock.assert_called_once_with(db)
    blocklist.assert_called_once_with(db, {})


@pytest.mark.parametrize(
    "conditions",
    [
        ["unknown_condition"],
        ["privacy_protection", "privacy_protection"],
        [None],
        "privacy_protection",
    ],
)
def test_invalid_conditions_fail_closed(safety, conditions):
    db, lock, blocklist = safety

    with pytest.raises(ValueError):
        job_safety.ensure_job_safe(
            db, {}, conditions, {"cost_usd": 0.02}
        )

    blocklist.assert_not_called()


def test_takedown_after_enqueue_blocks_execution(safety):
    db, lock, blocklist = safety

    blocklist.side_effect = HTTPException(
        409, detail="Skill under moderation"
    )

    with pytest.raises(HTTPException) as error:
        job_safety.ensure_job_safe(
            db, {}, [], {"cost_usd": 0.02}
        )

    assert error.value.status_code == 409
    lock.assert_called_once_with(db)


def test_database_failure_fails_closed(safety):
    db, lock, blocklist = safety

    lock.side_effect = ConnectionError("Unavailable")

    with pytest.raises(ConnectionError):
        job_safety.ensure_job_safe(
            db, {}, [], {"cost_usd": 0.02}
        )

    blocklist.assert_not_called()
