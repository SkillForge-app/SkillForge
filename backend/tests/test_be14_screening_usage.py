import pytest

from backend.app.services.screening_usage import (
    merge_screening_usage,
    require_screening_cost,
)


def test_screening_and_execution_cost():
    screening = {
        "cost_usd": 0.02,
        "calls": 1,
        "input_tokens": 100,
        "output_tokens": 20,
    }

    execution = {
        "cost_usd": 0.15,
        "calls": 3,
        "input_tokens": 500,
        "output_tokens": 200,
        "errors": 1,
    }

    result = merge_screening_usage(screening, execution)

    assert result["cost_usd"] == pytest.approx(0.17)
    assert result["calls"] == 4
    assert result["input_tokens"] == 600
    assert result["output_tokens"] == 220
    assert result["errors"] == 1


def test_zero_screening_cost():
    assert require_screening_cost({"cost_usd": 0.0}) == 0.0


def test_unknown_cost_is_not_zero():
    result = merge_screening_usage(
        {"cost_usd": None},
        {"cost_usd": 0.15},
    )

    assert result["cost_usd"] is None


@pytest.mark.parametrize(
    "usage",
    [
        None,
        {},
        {"cost_usd": None},
        {"cost_usd": -1},
        {"cost_usd": True},
        {"cost_usd": float("nan")},
        {"cost_usd": float("inf")},
    ],
)
def test_invalid_screening_cost_fails_closed(usage):
    with pytest.raises(ValueError):
        require_screening_cost(usage)
