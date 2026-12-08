from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any


def read_usage_cost(
    usage: Mapping[str, Any] | None,
) -> float | None:
    if usage is None:
        return None

    value = usage.get("cost_usd")

    if isinstance(value, bool):
        return None

    if not isinstance(value, (int, float)):
        return None

    try:
        cost = float(value)
    except (OverflowError, ValueError):
        return None

    if not math.isfinite(cost) or cost < 0:
        return None

    return cost


def calculate_job_cost(
    before: float | None,
    after: float | None,
) -> float | None:
    if before is None or after is None:
        return None

    if not math.isfinite(before) or not math.isfinite(after):
        return None

    if before < 0 or after < before:
        return None

    return after - before
