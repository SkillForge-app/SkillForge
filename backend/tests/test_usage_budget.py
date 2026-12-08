import pytest

from backend.app.core.config import settings
from backend.app.services.usage_limits import resolve_skill_budget


@pytest.fixture(autouse=True)
def budget(monkeypatch):
    monkeypatch.setattr(
        settings, "USER_SKILL_BUDGET_USD", 0.50
    )


def test_default_budget():
    assert resolve_skill_budget() == 0.50


def test_requested_budget_is_capped():
    assert resolve_skill_budget(100) == 0.50


def test_lower_requested_budget():
    assert resolve_skill_budget(0.20) == 0.20


def test_ai_limit_is_preserved():
    assert resolve_skill_budget(100, 0.30) == 0.30


@pytest.mark.parametrize(
    "value",
    [0, -1, True, "100", float("inf"), float("nan")],
)
def test_invalid_budget(value):
    with pytest.raises(ValueError):
        resolve_skill_budget(value)
