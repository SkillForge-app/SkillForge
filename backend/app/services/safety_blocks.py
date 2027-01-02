"""P0-1 (B-01): record each request the safety screen blocked.

A row holds only ids, the stage, the error code, the harm category and the
screen's usage. It never holds the request text, the answers or any message.
"""

import logging
import math
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.db.models import SafetyBlockLog
from backend.app.pipeline.safety_adapter import ScreeningRejected

logger = logging.getLogger(__name__)

BlockStage = Literal["analyze", "clarify"]


def _count(usage: dict[str, Any], key: str) -> int:
    value = usage.get(key, 0)

    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0

    return value


def _cost(usage: dict[str, Any]) -> float:
    value = usage.get("cost_usd", 0)

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0

    cost = float(value)

    return cost if math.isfinite(cost) and cost >= 0 else 0.0


def build_safety_block(
    rejection: ScreeningRejected,
    *,
    user_id: UUID,
    project_id: UUID,
    design_run_id: UUID | None,
    stage: BlockStage,
) -> SafetyBlockLog | None:
    """The audit row for a request_blocked rejection, or None for any other."""

    if rejection.error_code != "request_blocked":
        return None

    usage = rejection.usage if isinstance(rejection.usage, dict) else {}

    return SafetyBlockLog(
        user_id=user_id,
        project_id=project_id,
        design_run_id=design_run_id,
        stage=stage,
        error_code=rejection.error_code,
        category=rejection.category,
        calls=_count(usage, "calls"),
        input_tokens=_count(usage, "input_tokens"),
        output_tokens=_count(usage, "output_tokens"),
        cost_usd=_cost(usage),
    )


def record_safety_block(
    db: Session,
    rejection: ScreeningRejected,
    *,
    user_id: UUID,
    project_id: UUID,
    design_run_id: UUID | None,
    stage: BlockStage,
) -> None:
    """Add the audit row in a savepoint; the caller commits.

    A failed write is logged and swallowed: the user still gets the block, and
    whatever else the caller records in the same transaction is kept.
    """

    row = build_safety_block(
        rejection,
        user_id=user_id,
        project_id=project_id,
        design_run_id=design_run_id,
        stage=stage,
    )

    if row is None:
        return

    logger.warning(
        "Safety block: stage=%s category=%s user=%s project=%s run=%s "
        "calls=%d cost_usd=%.6f",
        stage,
        row.category,
        user_id,
        project_id,
        design_run_id,
        row.calls,
        row.cost_usd,
    )

    try:
        with db.begin_nested():
            db.add(row)
    except SQLAlchemyError:
        logger.exception(
            "Could not write the safety block audit row: stage=%s project=%s",
            stage,
            project_id,
        )
