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

    if conditions:
        raise ValueError("Job requires additional safety review.")

    lock_moderation_transaction(db)
    ensure_spec_not_blocked(db, spec_data)
