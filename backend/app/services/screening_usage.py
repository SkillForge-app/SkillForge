"""BE-14: Combine screening and execution usage."""

from typing import Any

from backend.app.core.job_cost import read_usage_cost


def merge_screening_usage(
    screening: dict[str, Any],
    execution: dict[str, Any],
) -> dict[str, Any]:
    screening_cost = read_usage_cost(screening)
    execution_cost = read_usage_cost(execution)

    result = dict(execution)

    for key in (
        "calls",
        "errors",
        "input_tokens",
        "output_tokens",
    ):
        result[key] = screening.get(key, 0) + execution.get(key, 0)

    result["cost_usd"] = (
        screening_cost + execution_cost
        if screening_cost is not None
        and execution_cost is not None
        else None
    )

    return result


def require_screening_cost(
    usage: dict[str, Any] | None,
) -> float:
    cost = read_usage_cost(usage)

    if cost is None:
        raise ValueError("Safety screening usage is unavailable.")

    return cost
