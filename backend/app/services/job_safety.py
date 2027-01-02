"""BE-14: Verify safety clearance before worker execution."""

from typing import Any

from sqlalchemy.orm import Session

from backend.app.services.moderation_blocklist import (
    ensure_spec_not_blocked,
    lock_moderation_transaction,
)
from backend.app.services.screening_usage import require_screening_cost


def ensure_job_safe(
    db: Session,
    spec_data: dict[str, Any],
    conditions: list[str] | None,
    screening_usage: dict[str, Any] | None,
) -> None:
    if conditions is None:
        raise ValueError("Job has no safety clearance.")

    require_screening_cost(screening_usage)
    ensure_job_clearance(db, spec_data, conditions)


def ensure_job_clearance(
    db: Session,
    spec_data: dict[str, Any],
    conditions: list[str] | None,
) -> None:
    """Validate existing safety clearance without another AI call."""
    if conditions is None:
        raise ValueError("Job has no safety clearance.")

    allowed_conditions = {
        "authorized_use_only",
        "no_operational_harm",
        "professional_disclaimer",
        "crisis_resources",
        "privacy_protection",
        "age_appropriate",
    }

    if not isinstance(conditions, list) or any(
        not isinstance(condition, str)
        or condition not in allowed_conditions
        for condition in conditions
    ):
        raise ValueError("Invalid safety clearance conditions.")

    if len(set(conditions)) != len(conditions):
        raise ValueError("Duplicate safety clearance conditions.")

    lock_moderation_transaction(db)
    ensure_spec_not_blocked(db, spec_data)
